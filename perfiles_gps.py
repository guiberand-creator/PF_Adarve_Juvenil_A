"""Panel "Perfiles de carga" de la página GPS.

Un solo panel con 4 gráficos de dispersión y un selector arriba:
  · 👥 Jugadores            -> cada punto es un jugador (media de sus sesiones en el rango/tipos elegidos)
  · 📅 Sesiones de un jugador -> cada punto es un tipo de sesión (MD-4 … MD, MD+1) de ese jugador,
                               con la media del equipo para ese mismo tipo de fondo en gris.
Pulsar un jugador en cualquier gráfico salta a sus sesiones.
"""
import re
from datetime import timedelta

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from utils import (quitar_exjugadores, nombre_bonito, nombre_corto, etiqueta_sesion, estilo_fig, mostrar_fig,
                   render_html, ROJO, NARANJA, AZUL, VERDE, NEUTRO, NEUTRO_TEXTO, TEXTO)

MODO_JUG = "👥 Jugadores"
MODO_SES = "📅 Sesiones de un jugador"

VARIABLES = {
    "Acc + Dec (nº)": "AccDec",
    "Player Load": "Player_Load",
    "Distancia total (m)": "Dist_Total",
    "HSR >18 km/h (m)": "Dist_18",
    "Sprint >25 km/h (m)": "Dist_25",
    ">28 km/h (m)": "Dist_28",
    "Sprints (nº)": "Sprints",
    "Aceleraciones (nº)": "Accels",
    "Deceleraciones (nº)": "Decels",
    "V. máx (km/h)": "Top_Speed",
}
ETIQ = {v: k for k, v in VARIABLES.items()}

# (clave, título, subtítulo, x, y, tamaño)
CUADROS = [
    ("neuro", "Perfil neuromuscular", "Acc + Dec vs Player Load", "AccDec", "Player_Load", None),
    ("meca", "Perfil mecánico", "Sprint (+25) vs HSR (+18) · tamaño = nº de sprints", "Dist_18", "Dist_25", "Sprints"),
    ("comb", "Perfil combinado", "Distancia total vs HSR (+18)", "Dist_Total", "Dist_18", None),
    ("inte", "Perfil de intensidad", "Sprint (+25) vs velocidad máxima", "Dist_25", "Top_Speed", None),
]

# Color fijo por tipo de sesión (sigue a la sesión, no a su posición en la lista)
COLOR_SESION = {"MD": ROJO, "MD-1": AZUL, "MD-2": "#A78BFA", "MD-3": "#F472B6", "MD-4": "#A3E635",
                "MD-5": "#FBBF24", "MD-6": "#2DD4BF", "MD+1": VERDE, "MD+2": "#34D399", "Entreno": "#94A3B8"}
ORDEN_SESION = ["MD+1", "MD+2", "MD-6", "MD-5", "MD-4", "MD-3", "MD-2", "MD-1", "MD", "Entreno"]


def _sesion_corta(tipo) -> str:
    t = str(tipo)
    if "partido" in t.lower():
        return "MD"
    t = etiqueta_sesion(t)
    t = re.sub(r"\s*\(.*\)", "", t).strip()
    return t or "Entreno"


def _fmt(v, col):
    if pd.isna(v):
        return "–"
    return f"{v:.1f}" if col == "Top_Speed" else f"{v:,.0f}".replace(",", ".")


def _tamanos(s):
    s = pd.to_numeric(s, errors="coerce")
    lo, hi = s.min(), s.max()
    if pd.isna(lo) or hi == lo:
        return np.full(len(s), 16.0)
    return (10 + 30 * (s - lo) / (hi - lo)).fillna(10).values


def _ejes(clave, x0, y0):
    """Ejes del cuadro: los de serie, cambiables con un pequeño menú ⚙️."""
    kx, ky = f"perf_x_{clave}", f"perf_y_{clave}"
    st.session_state.setdefault(kx, ETIQ[x0])
    st.session_state.setdefault(ky, ETIQ[y0])
    with st.popover("⚙️ Ejes"):
        st.selectbox("Eje X", list(VARIABLES), key=kx)
        st.selectbox("Eje Y", list(VARIABLES), key=ky)
        if st.button("Restaurar", key=f"perf_rst_{clave}"):
            st.session_state[kx], st.session_state[ky] = ETIQ[x0], ETIQ[y0]
            st.rerun()
    return VARIABLES[st.session_state[kx]], VARIABLES[st.session_state[ky]]


def _lineas_media(fig, mx, my):
    if pd.notna(mx):
        fig.add_vline(x=mx, line=dict(color="rgba(225,29,72,0.55)", dash="dot", width=1))
    if pd.notna(my):
        fig.add_hline(y=my, line=dict(color="rgba(225,29,72,0.55)", dash="dot", width=1))


def render_perfiles(df_master: pd.DataFrame, pos_de: dict, movil: bool, fecha_max):
    st.markdown("---")
    st.markdown("### Perfiles de carga")

    # ---- traspaso de estado desde un clic (antes de pintar los widgets) ----
    if "perf_pendiente" in st.session_state:
        jug = st.session_state.pop("perf_pendiente")
        st.session_state["perf_modo"] = MODO_SES
        st.session_state["perf_jug"] = jug
    if st.session_state.pop("perf_volver_pend", False):
        st.session_state["perf_modo"] = MODO_JUG
    st.session_state.setdefault("perf_modo", MODO_JUG)
    st.session_state.setdefault("perf_n", 0)

    d = df_master.copy()
    d = d[d.get("Valido_Media", True) == True]  # partidos de <60' fuera de las medias
    d["Dia"] = pd.to_datetime(d["Fecha"])
    d["Sesion"] = d["Tipo_Dia_Oficial"].apply(_sesion_corta)
    if "Dec_Max" in d:
        d["Dec_Max"] = d["Dec_Max"].abs()
    d["AccDec"] = d[["Accels", "Decels"]].sum(axis=1, min_count=1)
    if d.empty:
        st.info("No hay sesiones GPS para mostrar.")
        return
    f_min = d["Dia"].min().date()

    # ---- fila de controles ----
    c1, c2 = st.columns([1.3, 1]) if not movil else (st.container(), st.container())
    with c1:
        modo = st.segmented_control("Comparar", [MODO_JUG, MODO_SES], key="perf_modo") or MODO_JUG
    with c2:
        rango = st.date_input("Rango de fechas", value=(max(f_min, fecha_max - timedelta(days=56)), fecha_max),
                              min_value=f_min, max_value=fecha_max, format="DD/MM/YYYY", key="perf_rango")
    if isinstance(rango, (list, tuple)) and len(rango) == 2:
        desde, hasta = rango
    else:
        desde = hasta = rango[0] if isinstance(rango, (list, tuple)) else rango
    d = d[(d["Dia"].dt.date >= desde) & (d["Dia"].dt.date <= hasta)]

    tipos_opts = sorted(d["Sesion"].unique(), key=lambda t: ORDEN_SESION.index(t) if t in ORDEN_SESION else 99)
    if "perf_tipos" in st.session_state:
        st.session_state["perf_tipos"] = [t for t in (st.session_state["perf_tipos"] or []) if t in tipos_opts]
        tipos = st.pills("Tipo de sesión", tipos_opts, selection_mode="multi", key="perf_tipos")
    else:
        tipos = st.pills("Tipo de sesión", tipos_opts, selection_mode="multi", default=tipos_opts, key="perf_tipos")
    tipos = tipos or tipos_opts
    d = d[d["Sesion"].isin(tipos)]
    d["Posicion"] = d["Nombre"].map(pos_de).fillna(d.get("Posicion")).fillna("Sin posición")
    d_jug = quitar_exjugadores(d, "Nombre")   # los de baja no salen como punto (sí cuentan en las medias)

    if modo == MODO_JUG:
        pos_opts = [p for p in ["Defensa Central", "Defensa Lateral", "Mediocentro", "Mediapunta", "Extremo", "Delantero"]
                    if p in set(d_jug["Posicion"])] + sorted(set(d_jug["Posicion"]) - {"Defensa Central", "Defensa Lateral",
                    "Mediocentro", "Mediapunta", "Extremo", "Delantero", "Portero"})
        pos_sel = st.pills("Posición", pos_opts, selection_mode="multi", key="perf_pos") or pos_opts
        _render_jugadores(d, d_jug[d_jug["Posicion"].isin(pos_sel)], movil)
    else:
        jugadores = sorted(d_jug["Nombre"].unique(), key=nombre_bonito)
        if not jugadores:
            st.info("No hay sesiones con esos filtros.")
            return
        if st.session_state.get("perf_jug") not in jugadores:
            st.session_state["perf_jug"] = jugadores[0]
        cj, cb = st.columns([3, 1.2]) if not movil else (st.container(), st.container())
        with cj:
            jug = st.selectbox("Jugador", jugadores, format_func=nombre_bonito, key="perf_jug")
        with cb:
            st.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True) if not movil else None
            if st.button("👥 Ver toda la plantilla", key="perf_volver"):
                st.session_state["perf_volver_pend"] = True
                st.session_state["perf_n"] += 1
                st.rerun()
        _render_sesiones(d, jug, movil)


def _cuadricula(movil):
    if movil:
        return [st.container() for _ in CUADROS]
    a, b = st.columns(2)
    c, e = st.columns(2)
    return [a, b, c, e]


def _cabecera(cont, titulo, sub):
    render_html(f"<div style='margin:6px 0 -4px'><span style='font-weight:700;color:{TEXTO};font-size:15px'>{titulo}</span>"
                f"<br><span style='color:{NEUTRO_TEXTO};font-size:12px'>{sub}</span></div>", container=cont)


def _render_jugadores(d_todos, d, movil):
    if d.empty:
        st.info("No hay sesiones con esos filtros.")
        return
    cols = list(VARIABLES.values())
    # Medias del equipo: con TODOS los jugadores (sin filtro de posición), para que las líneas no se muevan
    eq = d_todos.groupby("Nombre")[cols].mean()
    res = d.groupby("Nombre").agg(**{c: (c, "mean") for c in cols}, N=("Fecha", "nunique")).reset_index()
    res["Posicion"] = res["Nombre"].map(d.drop_duplicates("Nombre").set_index("Nombre")["Posicion"])
    render_html(f"<div style='color:{NEUTRO_TEXTO};font-size:12px;margin:2px 0 4px'>Cada punto es la <b>media</b> de un jugador en las sesiones "
                f"elegidas ({len(res)} jugadores). Líneas = media del equipo. "
                f"<span style='color:{NARANJA}'>●</span> por encima en los dos ejes · <span style='color:{AZUL}'>●</span> por debajo en los dos. "
                f"<b>Pulsa un jugador</b> para ver sus sesiones.</div>")
    for cont, (clave, titulo, sub, x0, y0, tam) in zip(_cuadricula(movil), CUADROS):
        with cont:
            ch, cg = st.columns([5, 1.3])
            _cabecera(ch, titulo, sub)
            with cg:
                x, y = _ejes(clave, x0, y0)
            if (x, y) != (x0, y0):
                tam = None
            r = res.dropna(subset=[x, y])
            mx, my = eq[x].mean(), eq[y].mean()
            arriba, abajo = (r[x] >= mx) & (r[y] >= my), (r[x] < mx) & (r[y] < my)
            color = np.where(arriba, NARANJA, np.where(abajo, AZUL, "rgba(148,163,184,0.55)"))
            size = _tamanos(r[tam]) if tam else np.full(len(r), 13.0)
            fig = go.Figure()
            _lineas_media(fig, mx, my)
            extra = f"<br>{ETIQ[tam]}: %{{customdata[4]}}" if tam else ""
            fig.add_trace(go.Scatter(
                x=r[x], y=r[y], mode="markers+text", text=[nombre_corto(n) for n in r["Nombre"]],
                textposition="top center", textfont=dict(size=9 if movil else 10, color=NEUTRO_TEXTO),
                marker=dict(size=size, color=color, opacity=0.9, line=dict(width=1.5, color="#0E1117")),
                customdata=np.stack([r["Nombre"], [nombre_bonito(n) for n in r["Nombre"]], r["Posicion"], r["N"],
                                     [_fmt(v, tam) for v in (r[tam] if tam else r[x])]], axis=-1),
                hovertemplate=f"<b>%{{customdata[1]}}</b> · %{{customdata[2]}}<br>{ETIQ[x]}: %{{x:,.1f}}<br>{ETIQ[y]}: %{{y:,.1f}}"
                              f"{extra}<br>%{{customdata[3]}} sesiones<extra></extra>"))
            estilo_fig(fig, height=360 if movil else 390, leyenda_abajo=False)
            fig.update_layout(showlegend=False, margin=dict(l=10, r=10, t=10, b=10))
            fig.update_xaxes(title=dict(text=ETIQ[x], font=dict(size=11)), showgrid=True, gridcolor="rgba(255,255,255,0.05)")
            fig.update_yaxes(title=dict(text=ETIQ[y], font=dict(size=11)))
            ev = mostrar_fig(fig, key=f"perf_{clave}_{st.session_state['perf_n']}", on_select="rerun", selection_mode="points")
            pts = (ev or {}).get("selection", {}).get("points", []) if ev else []
            if pts and pts[0].get("customdata"):
                st.session_state["perf_pendiente"] = pts[0]["customdata"][0]
                st.session_state["perf_n"] += 1
                st.rerun()


def _render_sesiones(d, jug, movil):
    cols = list(VARIABLES.values())
    dj = d[d["Nombre"] == jug]
    if dj.empty:
        st.info("Este jugador no tiene sesiones con esos filtros.")
        return
    orden = lambda s: s.map(lambda t: ORDEN_SESION.index(t) if t in ORDEN_SESION else 99)
    pj = dj.groupby("Sesion").agg(**{c: (c, "mean") for c in cols}, N=("Fecha", "nunique")).reset_index()
    pj = pj.sort_values("Sesion", key=orden)
    # Referencia del equipo por tipo de sesión: media de las medias de cada jugador
    eq = d.groupby(["Sesion", "Nombre"])[cols].mean().groupby("Sesion").mean().reset_index()
    pos = dj["Posicion"].iloc[-1] if "Posicion" in dj else ""
    render_html(f"<div style='color:{NEUTRO_TEXTO};font-size:12px;margin:2px 0 4px'><b style='color:{TEXTO}'>{nombre_bonito(jug)}</b> · {pos} · "
                f"{dj['Fecha'].nunique()} sesiones. Cada punto de color es su <b>media por tipo de sesión</b>; "
                f"el punto gris es la media del equipo en ese mismo tipo. Líneas = su media en todas las sesiones elegidas.</div>")
    for cont, (clave, titulo, sub, x0, y0, tam) in zip(_cuadricula(movil), CUADROS):
        with cont:
            ch, cg = st.columns([5, 1.3])
            _cabecera(ch, titulo, sub)
            with cg:
                x, y = _ejes(clave, x0, y0)
            if (x, y) != (x0, y0):
                tam = None
            r = pj.dropna(subset=[x, y])
            e = eq[eq["Sesion"].isin(r["Sesion"])].dropna(subset=[x, y])
            fig = go.Figure()
            _lineas_media(fig, dj[x].mean(), dj[y].mean())
            # enlace jugador ↔ equipo en cada tipo de sesión
            for _, fila in r.iterrows():
                fe = e[e["Sesion"] == fila["Sesion"]]
                if len(fe):
                    fig.add_trace(go.Scatter(x=[fe[x].iloc[0], fila[x]], y=[fe[y].iloc[0], fila[y]], mode="lines",
                                             line=dict(color="rgba(148,163,184,0.25)", width=1), hoverinfo="skip"))
            fig.add_trace(go.Scatter(
                x=e[x], y=e[y], mode="markers", marker=dict(size=9, color=NEUTRO, line=dict(width=0)),
                customdata=e["Sesion"], hovertemplate=f"<b>Equipo · %{{customdata}}</b><br>{ETIQ[x]}: %{{x:,.1f}}<br>{ETIQ[y]}: %{{y:,.1f}}<extra></extra>"))
            size = _tamanos(pd.concat([r[tam], e[tam]]))[:len(r)] if tam else np.full(len(r), 15.0)
            extra = f"<br>{ETIQ[tam]}: %{{customdata[2]}}" if tam else ""
            fig.add_trace(go.Scatter(
                x=r[x], y=r[y], mode="markers+text", text=r["Sesion"], textposition="top center",
                textfont=dict(size=11, color=TEXTO),
                marker=dict(size=size, color=[COLOR_SESION.get(s, "#94A3B8") for s in r["Sesion"]],
                            line=dict(width=1.5, color="#0E1117")),
                customdata=np.stack([r["Sesion"], r["N"], [_fmt(v, tam) for v in (r[tam] if tam else r[x])]], axis=-1),
                hovertemplate=f"<b>%{{customdata[0]}}</b> · %{{customdata[1]}} sesiones<br>{ETIQ[x]}: %{{x:,.1f}}<br>{ETIQ[y]}: %{{y:,.1f}}"
                              f"{extra}<extra></extra>"))
            estilo_fig(fig, height=360 if movil else 390, leyenda_abajo=False)
            fig.update_layout(showlegend=False, margin=dict(l=10, r=10, t=10, b=10))
            fig.update_xaxes(title=dict(text=ETIQ[x], font=dict(size=11)), showgrid=True, gridcolor="rgba(255,255,255,0.05)")
            fig.update_yaxes(title=dict(text=ETIQ[y], font=dict(size=11)))
            mostrar_fig(fig, key=f"perf_s_{clave}")
