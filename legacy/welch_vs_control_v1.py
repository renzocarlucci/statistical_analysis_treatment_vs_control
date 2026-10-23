#!/usr/bin/env python3
"""
Comparación de k-1 tratamientos contra un control (vehículo).

ENTRADA: .xlsx en formato ANCHO
    - Fila 1: nombres de grupo (una columna por grupo).
    - Debajo: solo números; celdas vacías si un grupo tiene menor n.
    - La PRIMERA columna es el control (o usar --control NOMBRE).

FLUJO
    0. Lectura y validación.
    1. Revisión de datos: descriptivos, outliers por z robusto (mediana/MAD,
       |z| > 3.5, Iglewicz & Hoaglin) -> solo se MARCAN; efecto techo/piso
       si se indica --rango.
    2. Varianzas: s^2 por grupo, cociente vs. control, máx/mín,
       Brown-Forsythe global y de a pares vs. control (descriptivo).
    3. Normalidad: Shapiro-Wilk sobre residuos estandarizados por grupo
       ((x - media)/DE) + Q-Q; Shapiro por grupo solo descriptivo.
    4. Método (--metodo), decisión GLOBAL para toda la familia:
         welch    (defecto) t de Welch vs. control + Holm
         student  Dunnett (varianza combinada; ajuste propio)
         bm       Brunner-Munzel por permutación (exacta si es factible) + Holm
         auto     no normal -> bm; normal y homocedástico -> student;
                  normal y heterocedástico -> welch
                  (procedimiento en dos etapas: se advierte en la salida)
    5. Efectos: diferencia de medias + IC individual + IC simultáneo
       (Welch: Bonferroni; Dunnett: propio). BM: p^ = P(Trat > Ctrl) con IC.
       g de Hedges solo en la rama student.
    6. Ómnibus del mismo tipo que el método (Welch ANOVA / ANOVA /
       Kruskal-Wallis): solo informativo, NO condiciona el paso 5.
    7. Sensibilidad: se repite el análisis principal sin los valores marcados.

USO
    python welch_vs_control.py datos.xlsx
    python welch_vs_control.py datos.xlsx --rango 0 100
    python welch_vs_control.py datos.xlsx --metodo auto --alpha-diag 0.05
"""

import argparse
import sys
from itertools import combinations
from math import comb
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

MAX_PERM_EXACTAS = 200_000   # por encima: Monte Carlo
N_PERM_MC = 100_000


# ============================================================================
# 0. Lectura
# ============================================================================
def leer_datos(path, sheet=None, control=None):
    df = pd.read_excel(path, sheet_name=sheet if sheet is not None else 0)
    df.columns = [str(c).strip() for c in df.columns]
    df = df.loc[:, ~df.columns.str.startswith("Unnamed")]

    grupos = {}
    for col in df.columns:
        serie = df[col].dropna()
        num = pd.to_numeric(serie, errors="coerce")
        malos = serie[num.isna()]
        if len(malos):
            sys.exit(f"ERROR: la columna '{col}' tiene valores no numéricos: "
                     f"{list(malos.values)[:5]}. Dejá solo números o celdas vacías.")
        grupos[col] = num.to_numpy(dtype=float)

    if control is None:
        control = df.columns[0]
    if control not in grupos:
        sys.exit(f"ERROR: no encuentro la columna control '{control}'. "
                 f"Columnas: {list(grupos)}")
    for g, x in grupos.items():
        if len(x) < 3:
            sys.exit(f"ERROR: el grupo '{g}' tiene n={len(x)} (<3).")
        if np.var(x, ddof=1) == 0:
            sys.exit(f"ERROR: el grupo '{g}' tiene varianza cero.")

    orden = [control] + [g for g in grupos if g != control]
    return {g: grupos[g] for g in orden}, control


# ============================================================================
# 1. Revisión de datos
# ============================================================================
def descriptivos(grupos):
    return pd.DataFrame([{
        "grupo": g, "n": len(x), "media": x.mean(), "DE": x.std(ddof=1),
        "EE": x.std(ddof=1) / np.sqrt(len(x)), "mediana": np.median(x),
        "min": x.min(), "max": x.max()} for g, x in grupos.items()])


def z_robusto(x):
    med = np.median(x)
    mad = np.median(np.abs(x - med))
    if mad > 0:
        return 0.6745 * (x - med) / mad
    meanad = np.mean(np.abs(x - med))          # variante para MAD = 0
    return (x - med) / (1.253314 * meanad) if meanad > 0 else np.zeros_like(x)


def revisar_outliers(grupos, umbral):
    filas, mascaras = [], {}
    for g, x in grupos.items():
        z = z_robusto(x)
        m = np.abs(z) > umbral
        mascaras[g] = m
        for v, zi in zip(x[m], z[m]):
            filas.append({"grupo": g, "valor": v, "z_robusto": zi,
                          "mediana_grupo": np.median(x)})
    cols = ["grupo", "valor", "z_robusto", "mediana_grupo"]
    return pd.DataFrame(filas, columns=cols), mascaras


def revisar_rango(grupos, control, lo, hi, avisos):
    tol = 0.05 * (hi - lo)
    filas = []
    for g, x in grupos.items():
        med = np.median(x)
        filas.append({"grupo": g, "mediana": med,
                      "frac_cerca_piso": np.mean(x <= lo + tol),
                      "frac_cerca_techo": np.mean(x >= hi - tol)})
        if g == control:
            continue
        if med >= hi - tol:
            avisos.append(f"Efecto TECHO en '{g}' (mediana {med:.3g}, límite {hi}): "
                          "varianza truncada; a esta concentración no se puede "
                          "graduar su potencia frente a otros activos.")
    return pd.DataFrame(filas)


# ============================================================================
# 2. Varianzas
# ============================================================================
def analizar_varianzas(grupos, control):
    c = grupos[control]
    vc = c.var(ddof=1)
    filas = []
    for g, x in grupos.items():
        fila = {"grupo": g, "n": len(x), "varianza": x.var(ddof=1),
                "DE": x.std(ddof=1), "cociente_var_vs_control": x.var(ddof=1) / vc,
                "BF_vs_control_F": np.nan, "BF_vs_control_p": np.nan}
        if g != control:
            F, p = stats.levene(x, c, center="median")
            fila.update(BF_vs_control_F=F, BF_vs_control_p=p)
        filas.append(fila)
    tabla = pd.DataFrame(filas)
    F, p = stats.levene(*grupos.values(), center="median")
    v = tabla["varianza"]
    glob = {"BF_global_F": F, "BF_global_p": p, "cociente_max_min": v.max() / v.min()}
    return tabla, glob


# ============================================================================
# 3. Normalidad
# ============================================================================
def analizar_normalidad(grupos):
    filas = []
    for g, x in grupos.items():
        W, p = stats.shapiro(x)
        filas.append({"sobre": g, "n": len(x), "W": W, "p": p})
    resid = np.concatenate([(x - x.mean()) / x.std(ddof=1) for x in grupos.values()])
    W, p = stats.shapiro(resid)
    filas.append({"sobre": "RESIDUOS ESTANDARIZADOS (agrupados)",
                  "n": len(resid), "W": W, "p": p})
    return pd.DataFrame(filas), resid, p


# ============================================================================
# Utilidades
# ============================================================================
def holm(p):
    p = np.asarray(p, dtype=float)
    m = len(p)
    adj = np.empty(m)
    acum = 0.0
    for rango, i in enumerate(np.argsort(p)):
        acum = max(acum, (m - rango) * p[i])
        adj[i] = min(1.0, acum)
    return adj


def pct(alpha):
    return f"{round(100 * (1 - alpha))}"


# ============================================================================
# 4-5. Métodos de comparación vs. control
# ============================================================================
def comp_welch(grupos, control, alpha):
    c = grupos[control]
    nc, mc, vc = len(c), c.mean(), c.var(ddof=1)
    trat = [g for g in grupos if g != control]
    m_fam, P = len(trat), pct(alpha)
    filas = []
    for g in trat:
        x = grupos[g]
        nt, mt, vt = len(x), x.mean(), x.var(ddof=1)
        d = mt - mc
        se = np.sqrt(vt / nt + vc / nc)
        gl = (vt / nt + vc / nc) ** 2 / ((vt / nt) ** 2 / (nt - 1) + (vc / nc) ** 2 / (nc - 1))
        t = d / se
        q = stats.t.ppf(1 - alpha / 2, gl)
        qb = stats.t.ppf(1 - alpha / (2 * m_fam), gl)
        filas.append({"tratamiento": g, "n_trat": nt, "n_ctrl": nc,
                      "media_trat": mt, "media_ctrl": mc, "diferencia": d,
                      f"IC{P}_inf": d - q * se, f"IC{P}_sup": d + q * se,
                      f"IC{P}_simult_inf": d - qb * se, f"IC{P}_simult_sup": d + qb * se,
                      "estadistico_t": t, "gl": gl,
                      "p_crudo": 2 * stats.t.sf(abs(t), gl)})
    res = pd.DataFrame(filas)
    res["p_ajustado"] = holm(res["p_crudo"])
    res["ajuste"] = "Holm"
    return res


def comp_dunnett(grupos, control, alpha):
    c = grupos[control]
    nc, mc = len(c), c.mean()
    trat = [g for g in grupos if g != control]
    P = pct(alpha)
    r = stats.dunnett(*[grupos[g] for g in trat], control=c)
    ci = r.confidence_interval(confidence_level=1 - alpha)
    N = sum(len(x) for x in grupos.values())
    k = len(grupos)
    gl = N - k
    mse = sum((len(x) - 1) * x.var(ddof=1) for x in grupos.values()) / gl
    q = stats.t.ppf(1 - alpha / 2, gl)
    filas = []
    for i, g in enumerate(trat):
        x = grupos[g]
        nt, mt, vt = len(x), x.mean(), x.var(ddof=1)
        d = mt - mc
        se = np.sqrt(mse * (1 / nt + 1 / nc))
        sp = np.sqrt(((nt - 1) * vt + (nc - 1) * c.var(ddof=1)) / (nt + nc - 2))
        J = 1 - 3 / (4 * (nt + nc) - 9)
        filas.append({"tratamiento": g, "n_trat": nt, "n_ctrl": nc,
                      "media_trat": mt, "media_ctrl": mc, "diferencia": d,
                      f"IC{P}_inf": d - q * se, f"IC{P}_sup": d + q * se,
                      f"IC{P}_simult_inf": ci.low[i], f"IC{P}_simult_sup": ci.high[i],
                      "estadistico_t": d / se, "gl": gl,
                      "p_crudo": 2 * stats.t.sf(abs(d / se), gl),
                      "p_ajustado": r.pvalue[i], "g_Hedges": J * d / sp})
    res = pd.DataFrame(filas)
    res["ajuste"] = "Dunnett"
    return res


def _bm(x, y):
    """Brunner-Munzel; x = control, y = tratado. Devuelve W, gl, p^, EE(p^)."""
    nx, ny = len(x), len(y)
    N = nx + ny
    rc = stats.rankdata(np.concatenate([x, y]))
    rcx, rcy = rc[:nx], rc[nx:]
    rx, ry = stats.rankdata(x), stats.rankdata(y)
    mx, my = rcx.mean(), rcy.mean()
    Sx = ((rcx - rx - mx + (nx + 1) / 2) ** 2).sum() / (nx - 1)
    Sy = ((rcy - ry - my + (ny + 1) / 2) ** 2).sum() / (ny - 1)
    den = nx * Sx + ny * Sy
    phat = (my - (ny + 1) / 2) / nx               # P(Ctrl < Trat) + 0.5 P(=)
    num = nx * ny * (phat - 0.5)
    if den <= 1e-12:                              # separación completa
        W = np.sign(num) * np.inf if num != 0 else 0.0
        gl = np.nan
    else:
        W = num / np.sqrt(den)
        a, b = (nx * Sx) ** 2 / (ny - 1), (ny * Sy) ** 2 / (nx - 1)
        gl = den ** 2 / (a + b) if (a + b) > 0 else np.nan
    return W, gl, phat, np.sqrt(den) / (nx * ny)


def _bm_perm_p(x, y, rng):
    W_obs = abs(_bm(x, y)[0])
    z = np.concatenate([x, y])
    N, nx = len(z), len(x)
    total = comb(N, nx)
    tol = 1 - 1e-10
    if total <= MAX_PERM_EXACTAS:
        cuenta = 0
        mask = np.zeros(N, dtype=bool)
        for idx in combinations(range(N), nx):
            mask[:] = False
            mask[list(idx)] = True
            if abs(_bm(z[mask], z[~mask])[0]) >= W_obs * tol:
                cuenta += 1
        return cuenta / total, "exacta", 2 / total
    cuenta = 0
    for _ in range(N_PERM_MC):
        perm = rng.permutation(z)
        if abs(_bm(perm[:nx], perm[nx:])[0]) >= W_obs * tol:
            cuenta += 1
    return (cuenta + 1) / (N_PERM_MC + 1), f"Monte Carlo ({N_PERM_MC})", 1 / (N_PERM_MC + 1)


def comp_bm(grupos, control, alpha, rng):
    c = grupos[control]
    P = pct(alpha)
    filas = []
    for g in [g for g in grupos if g != control]:
        x = grupos[g]
        W, gl, ph, se = _bm(c, x)
        p, tipo, pmin = _bm_perm_p(c, x, rng)
        if np.isfinite(gl) and se > 0:
            q = stats.t.ppf(1 - alpha / 2, gl)
            lo, hi = max(0.0, ph - q * se), min(1.0, ph + q * se)
        else:
            lo = hi = np.nan                       # no estimable (separación completa)
        filas.append({"tratamiento": g, "n_trat": len(x), "n_ctrl": len(c),
                      "mediana_trat": np.median(x), "mediana_ctrl": np.median(c),
                      "dif_medianas": np.median(x) - np.median(c),
                      "p_hat_P(Trat>Ctrl)": ph,
                      f"IC{P}_p_hat_inf_asint": lo, f"IC{P}_p_hat_sup_asint": hi,
                      "estadistico_W": W, "gl": gl, "p_crudo": p,
                      "p_min_alcanzable": pmin, "permutacion": tipo})
    res = pd.DataFrame(filas)
    res["p_ajustado"] = holm(res["p_crudo"])
    res["ajuste"] = "Holm"
    return res


def comparar(grupos, control, metodo, alpha, rng):
    if metodo == "welch":
        r = comp_welch(grupos, control, alpha)
    elif metodo == "student":
        r = comp_dunnett(grupos, control, alpha)
    else:
        r = comp_bm(grupos, control, alpha, rng)
    r["signif"] = r["p_ajustado"] < alpha
    return r


# ============================================================================
# 6. Ómnibus (informativo)
# ============================================================================
def welch_anova(grupos):
    x = list(grupos.values())
    k = len(x)
    n = np.array([len(v) for v in x], dtype=float)
    m = np.array([v.mean() for v in x])
    w = n / np.array([v.var(ddof=1) for v in x])
    W = w.sum()
    mw = (w * m).sum() / W
    A = (w * (m - mw) ** 2).sum() / (k - 1)
    lam = ((1 - w / W) ** 2 / (n - 1)).sum()
    F = A / (1 + 2 * (k - 2) / (k ** 2 - 1) * lam)
    gl2 = (k ** 2 - 1) / (3 * lam)
    return F, k - 1, gl2, stats.f.sf(F, k - 1, gl2)


def omnibus(grupos, metodo):
    if metodo == "welch":
        F, g1, g2, p = welch_anova(grupos)
        return pd.DataFrame([{"prueba": "Welch ANOVA", "estadistico": F,
                              "gl1": g1, "gl2": g2, "p": p}])
    if metodo == "student":
        F, p = stats.f_oneway(*grupos.values())
        N = sum(len(x) for x in grupos.values())
        return pd.DataFrame([{"prueba": "ANOVA clásico", "estadistico": F,
                              "gl1": len(grupos) - 1, "gl2": N - len(grupos), "p": p}])
    H, p = stats.kruskal(*grupos.values())
    return pd.DataFrame([{"prueba": "Kruskal-Wallis", "estadistico": H,
                          "gl1": len(grupos) - 1, "gl2": np.nan, "p": p}])


# ============================================================================
# 7. Sensibilidad
# ============================================================================
def sensibilidad(grupos, control, mascaras, metodo, alpha, principal, rng, avisos):
    if not any(m.any() for m in mascaras.values()):
        return None
    g2 = {}
    for g, x in grupos.items():
        xr = x[~mascaras[g]]
        if len(xr) < 3 or np.var(xr, ddof=1) == 0:
            avisos.append(f"Sensibilidad: '{g}' quedaría con n<3 o varianza 0; "
                          "se usaron todos sus valores.")
            xr = x
        g2[g] = xr
    sens = comparar(g2, control, metodo, alpha, rng)
    efecto = "diferencia" if "diferencia" in principal else "p_hat_P(Trat>Ctrl)"
    out = pd.DataFrame({
        "tratamiento": principal["tratamiento"],
        "excluidos_trat": [int(mascaras[g].sum()) for g in principal["tratamiento"]],
        "excluidos_ctrl": int(mascaras[control].sum()),
        f"{efecto}_principal": principal[efecto],
        f"{efecto}_sensib": sens[efecto],
        "p_ajustado_principal": principal["p_ajustado"],
        "p_ajustado_sensib": sens["p_ajustado"],
        "signif_principal": principal["signif"],
        "signif_sensib": sens["signif"]})
    out["cambia_conclusion"] = out["signif_principal"] != out["signif_sensib"]
    return out


# ============================================================================
# Gráficos
# ============================================================================
def graficos(grupos, resid, mascaras, outdir, stem):
    fig, ax = plt.subplots(figsize=(4.5, 4.5))
    stats.probplot(resid, dist="norm", plot=ax)
    ax.set_title("Q-Q de residuos estandarizados por grupo")
    fig.tight_layout()
    fig.savefig(outdir / f"{stem}_qq_residuos.png", dpi=200)
    plt.close(fig)

    rng = np.random.default_rng(0)
    fig, ax = plt.subplots(figsize=(1.2 + 0.95 * len(grupos), 4.8))
    for i, (g, x) in enumerate(grupos.items()):
        jit = rng.uniform(-0.12, 0.12, len(x))
        m = mascaras[g]
        ax.scatter(i + jit[~m], x[~m], s=24, alpha=0.85,
                   color="0.45" if i == 0 else "#2a6f97", zorder=3)
        if m.any():
            ax.scatter(i + jit[m], x[m], s=46, marker="x", color="#c0392b",
                       zorder=4, label="marcado (|z rob.|>umbral)")
        ax.errorbar(i + 0.3, x.mean(), yerr=x.std(ddof=1), fmt="_", color="k",
                    capsize=4, markersize=12, zorder=5)
    h, l = ax.get_legend_handles_labels()
    if h:
        ax.legend(h[:1], l[:1], frameon=False, fontsize=8, loc="best")
    ax.set_xticks(range(len(grupos)))
    ax.set_xticklabels(list(grupos), rotation=45, ha="right")
    ax.set_ylabel("valor")
    ax.set_title("Datos crudos (media ± DE)")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(outdir / f"{stem}_datos_crudos.png", dpi=200)
    plt.close(fig)


# ============================================================================
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("xlsx")
    ap.add_argument("--control", default=None, help="columna control (defecto: la primera)")
    ap.add_argument("--sheet", default=None, help="hoja del Excel (defecto: la primera)")
    ap.add_argument("--metodo", choices=["welch", "student", "bm", "auto"], default="welch")
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--alpha-diag", type=float, default=0.05,
                    help="umbral de los diagnósticos (solo para --metodo auto)")
    ap.add_argument("--z-outlier", type=float, default=3.5)
    ap.add_argument("--rango", type=float, nargs=2, metavar=("MIN", "MAX"), default=None,
                    help="límites de la variable, p. ej. 0 100 para %% de inhibición")
    ap.add_argument("--semilla", type=int, default=12345)
    ap.add_argument("--outdir", default=None)
    a = ap.parse_args()

    path = Path(a.xlsx)
    outdir = Path(a.outdir) if a.outdir else path.parent
    outdir.mkdir(parents=True, exist_ok=True)
    stem = path.stem
    rng = np.random.default_rng(a.semilla)
    avisos = []

    # 0-1
    grupos, control = leer_datos(path, a.sheet, a.control)
    desc = descriptivos(grupos)
    outl, mascaras = revisar_outliers(grupos, a.z_outlier)
    rango = revisar_rango(grupos, control, *a.rango, avisos) if a.rango else None
    # 2-3
    var_tab, var_glob = analizar_varianzas(grupos, control)
    norm_tab, resid, p_norm = analizar_normalidad(grupos)

    # 4
    if a.metodo == "auto":
        normal = p_norm >= a.alpha_diag
        homo = var_glob["BF_global_p"] >= a.alpha_diag
        metodo = "bm" if not normal else ("student" if homo else "welch")
        razon = (f"auto: Shapiro residuos est. p={p_norm:.3g} "
                 f"({'no rechaza' if normal else 'rechaza'}); Brown-Forsythe global "
                 f"p={var_glob['BF_global_p']:.3g} ({'no rechaza' if homo else 'rechaza'}) "
                 f"-> {metodo}")
        avisos.append("Método elegido por pretests (procedimiento en dos etapas): el "
                      "error tipo I global no es exactamente el nominal (Zimmerman 2004; "
                      "Rasch et al. 2011). Con n<10 los pretests tienen muy poca potencia.")
    else:
        metodo, razon = a.metodo, f"pre-especificado: {a.metodo}"
    nombre = {"welch": "t de Welch + Holm", "student": "Dunnett",
              "bm": "Brunner-Munzel (permutación) + Holm"}[metodo]

    # 5-7
    comp = comparar(grupos, control, metodo, a.alpha, rng)
    omni = omnibus(grupos, metodo)
    sens = sensibilidad(grupos, control, mascaras, metodo, a.alpha, comp, rng, avisos)

    if metodo == "student" and var_glob["cociente_max_min"] > 4:
        avisos.append(f"Dunnett con cociente de varianzas máx/mín = "
                      f"{var_glob['cociente_max_min']:.3g} (>4): la varianza combinada "
                      "subestima el error de los grupos más dispersos y sus IC quedan "
                      "falsamente angostos. Considerar --metodo welch.")
    if metodo == "bm":
        avisos.append("IC de p^ asintóticos: con n<10 son aproximados; el p-valor "
                      "es por permutación y no depende de esa aproximación.")
        if (comp["p_min_alcanzable"] * len(comp) > a.alpha).any():
            avisos.append("Con estos n, algún p de permutación no puede llegar a "
                          "significancia tras Holm aunque la separación sea completa.")
    if len(outl):
        avisos.append(f"{len(outl)} valor(es) marcado(s) como extremos: revisar si "
                      "comparten día/placa/cultivo (posible efecto de lote). No se "
                      "excluyeron del análisis principal.")
    if sens is not None and sens["cambia_conclusion"].any():
        avisos.append("La conclusión CAMBIA al excluir valores marcados en: " +
                      ", ".join(sens.loc[sens["cambia_conclusion"], "tratamiento"]))

    # ---- salida en pantalla
    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 40)
    pd.set_option("display.float_format", lambda v: f"{v:.4g}")
    sec = lambda t: print(f"\n== {t} ==")
    print(f"\nControl: {control} | tratamientos: {len(grupos) - 1} | método: {nombre}")
    print(f"Elección: {razon}")
    sec("1. Descriptivos");  print(desc.to_string(index=False))
    sec(f"1. Valores marcados (|z robusto| > {a.z_outlier})")
    print(outl.to_string(index=False) if len(outl) else "ninguno")
    if rango is not None:
        sec("1. Cercanía a los límites del rango");  print(rango.to_string(index=False))
    sec("2. Varianzas (descriptivo)");  print(var_tab.to_string(index=False))
    print(f"Brown-Forsythe global: F={var_glob['BF_global_F']:.4g}, "
          f"p={var_glob['BF_global_p']:.4g} | cociente var máx/mín = "
          f"{var_glob['cociente_max_min']:.3g}")
    sec("3. Normalidad (fila clave: residuos estandarizados)")
    print(norm_tab.to_string(index=False))
    sec(f"4-5. PRINCIPAL: {nombre}, vs. {control}")
    print(comp.drop(columns=["ajuste"]).to_string(index=False))
    sec("6. Ómnibus (informativo, no condiciona lo anterior)")
    print(omni.to_string(index=False))
    sec("7. Sensibilidad (sin valores marcados)")
    print(sens.to_string(index=False) if sens is not None else "no aplica (nada marcado)")
    if avisos:
        sec("ADVERTENCIAS")
        for t in avisos:
            print(" - " + t)

    # ---- archivos
    xlsx_out = outdir / f"{stem}_resultados.xlsx"
    with pd.ExcelWriter(xlsx_out) as w:
        pd.DataFrame({"campo": ["control", "metodo", "eleccion", "alpha", "z_outlier"],
                      "valor": [control, nombre, razon, a.alpha, a.z_outlier]}
                     ).to_excel(w, sheet_name="metodo", index=False)
        comp.to_excel(w, sheet_name="comparaciones", index=False)
        if sens is not None:
            sens.to_excel(w, sheet_name="sensibilidad", index=False)
        omni.to_excel(w, sheet_name="omnibus", index=False)
        var_tab.to_excel(w, sheet_name="varianzas", index=False)
        pd.DataFrame([var_glob]).to_excel(w, sheet_name="varianzas_global", index=False)
        norm_tab.to_excel(w, sheet_name="normalidad", index=False)
        outl.to_excel(w, sheet_name="outliers", index=False)
        if rango is not None:
            rango.to_excel(w, sheet_name="rango", index=False)
        desc.to_excel(w, sheet_name="descriptivos", index=False)
        pd.DataFrame({"advertencia": avisos}).to_excel(w, sheet_name="advertencias", index=False)
    graficos(grupos, resid, mascaras, outdir, stem)
    print(f"\nResultados: {xlsx_out}")
    print(f"Gráficos:   {stem}_qq_residuos.png, {stem}_datos_crudos.png (en {outdir})")


if __name__ == "__main__":
    main()
