#!/usr/bin/env python3
"""
welch_vs_control.py  (v2) - k-1 tratamientos contra un control común
=====================================================================

Herramienta general para cualquier respuesta continua medida en un diseño de
UN factor con un grupo control (vehículo) y k-1 tratamientos, con o sin un
factor de agrupamiento (día, lote, placa, cultivo, animal...).

El script produce: (a) un análisis principal PRE-ESPECIFICADO, (b) todos los
diagnósticos (tablas y gráficos), (c) análisis de sensibilidad, (d) un análisis
de precisión para planificar el próximo experimento y (e) un texto de
interpretación automática con una lista de verificación antes de reportar.

-------------------------------------------------------------------------------
1. QUÉ PREGUNTA RESPONDE (y cuál NO)
-------------------------------------------------------------------------------
Estimando principal, para cada tratamiento i:

    Δi = E[Y | tratamiento i] - E[Y | control]     (en unidades de Y)

definido para la población de mediciones que describe el protocolo (sistema,
condiciones de medición, criterios de calidad). Si el protocolo cambia, cambia
el estimando: reportar el protocolo es parte del resultado.

Responde:
  * ¿Qué tratamientos difieren del control?             H0: Δi = 0
  * ¿Cuáles superan un efecto mínimo relevante δ?        H0: Δi <= δ   (--delta)
  * ¿Cuáles tienen un efecto despreciable (|Δi| < δ)?    IC simultáneo dentro de ±δ
  * ¿Qué magnitud de efecto es compatible con los datos? IC individuales y simultáneos

NO responde (y ningún método estadístico aplicado a ESTOS datos lo arregla):
  * Comparaciones entre tratamientos: son otra familia, a pre-especificar.
  * Potencia (IC50/EC50, pendiente de Hill, Emax) ni orden de potencia: una sola
    concentración no los identifica. Dos compuestos con 90 % de efecto a la misma
    concentración pueden diferir 100 veces en IC50. Hace falta una curva
    concentración-respuesta (>= 5-6 concentraciones que abarquen la IC50; ajustar
    log IC50, no IC50; modelo no lineal, de efectos mixtos si hay agrupamiento).
  * Selectividad entre dos sistemas medidos a una sola concentración (mismo
    problema: queda confundida con la potencia).
  * Relevancia clínica: depende de la concentración ensayada frente a la
    exposición libre (no unida a proteínas) en plasma o tejido.

-------------------------------------------------------------------------------
2. LA UNIDAD EXPERIMENTAL (el supuesto que más importa y que ninguna prueba mira)
-------------------------------------------------------------------------------
Todas las pruebas suponen observaciones INDEPENDIENTES. Si varias mediciones
comparten día, lote, placa o preparación, están correlacionadas y:
  * los EE son demasiado chicos y los gl demasiado grandes (anticonservador);
    con m mediciones por bloque y correlación intraclase ICC, el n efectivo es
    aprox. n / (1 + (m - 1) * ICC);
  * si los tratamientos se midieron en bloques distintos (p. ej. cada
    tratamiento en su propio día), tratamiento y bloque quedan CONFUNDIDOS:
    ningún modelo los separa. Hay que rediseñar.
Si existe la información de bloque, usar --formato largo --col-bloque. El script
entonces informa la tabla grupo x bloque, el ICC, el efecto de diseño y repite
el análisis sobre medias por bloque (bloque = unidad experimental).
Modelo recomendado si hay >= 5 bloques y los tratamientos están repartidos
entre ellos (no disponible en scipy/statsmodels con varianzas por grupo; en R):

    library(nlme); library(emmeans)
    fit <- lme(valor ~ grupo, random = ~ 1 | bloque,
               weights = varIdent(form = ~ 1 | grupo), data = d)
    contrast(emmeans(fit, "grupo"), "trt.vs.ctrl", ref = 1, adjust = "holm")

-------------------------------------------------------------------------------
3. PRINCIPIOS DE DISEÑO DEL ANÁLISIS (por qué el script hace lo que hace)
-------------------------------------------------------------------------------
  a) El método principal se fija ANTES de ver los datos (--metodo). Los
     diagnósticos DESCRIBEN la adecuación del modelo y disparan análisis de
     sensibilidad; NO eligen el método. Los procedimientos "pruebo supuestos y
     después elijo la prueba" tienen error tipo I distorsionado y, con n < 10,
     los pretests casi no tienen potencia: "no rechaza" NO significa "se cumple".
  b) Por defecto: t de Welch contra el control + Holm. Mantiene el error tipo I
     con varianzas distintas y pierde muy poco si son iguales.
  c) No se transforman los datos a posteriori. Elegir una transformación porque
     "pasa" una prueba sobre los mismos datos invalida los p y cambia el
     estimando. Una transformación es legítima solo si se pre-especifica desde el
     modelo de medición o con datos históricos (ver hoja relacion_media_var).
  d) No se redefine la forma de calcular residuos hasta "pasar" la normalidad.
     Eso garantiza pasar cualquier prueba y la vuelve inútil.
  e) El ómnibus (ANOVA/Welch ANOVA/Kruskal-Wallis) es informativo y NO
     condiciona las comparaciones: Holm ya controla el error de familia.
  f) Kruskal-Wallis seguido de Dunnett NO es un procedimiento coherente: KW es
     de rangos, Dunnett es paramétrico con varianza común. Si se abandona la
     normalidad, Dunnett la vuelve a suponer; si hay heterocedasticidad, la
     varianza combinada de Dunnett da IC falsamente angostos para los grupos
     dispersos. El análogo de rangos de Dunnett es la prueba de Steel; bajo
     heterocedasticidad, Brunner-Munzel + Holm (--metodo bm).
  g) Outliers: se MARCAN (z robusto), nunca se excluyen del análisis principal.
     Excluir solo por causa técnica documentada; la sensibilidad sin marcados
     muestra fragilidad, no autoriza a reportar esa versión.
  h) No se calcula "potencia observada" (potencia post hoc con el efecto
     observado): es una transformación del p y no agrega información. La hoja
     de precisión es PROSPECTIVA: tamaño muestral para el próximo experimento.

-------------------------------------------------------------------------------
4. ENTRADA
-------------------------------------------------------------------------------
  --formato ancho (defecto): .xlsx/.csv con una columna por grupo; fila 1 =
      nombres; debajo solo números (celdas vacías si un grupo tiene menor n).
      La primera columna es el control (o --control NOMBRE). Sin bloques.
  --formato largo: una fila por medición, con columnas de grupo y valor
      (--col-grupo, --col-valor) y opcionalmente de bloque (--col-bloque).

-------------------------------------------------------------------------------
5. SALIDAS Y CÓMO LEERLAS (ver también la hoja LEEME del Excel)
-------------------------------------------------------------------------------
  Clasificación de cada tratamiento (requiere --delta para las categorías
  de relevancia; sin --delta solo se distingue "distinto / no detectado"):
    RELEVANTE ........................ evidencia de |Δ| > δ (prueba contra δ,
                                       ajustada por multiplicidad).
    DISTINTO; RELEVANCIA NO ESTABLECIDA  Δ ≠ 0, pero no hay evidencia de que
                                       supere δ. Probablemente efecto pequeño o
                                       estimación imprecisa.
    DISTINTO PERO DESPRECIABLE ....... Δ ≠ 0 y el IC simultáneo queda por debajo
                                       de δ: real pero sin interés práctico.
    DESPRECIABLE ..................... no distinto de 0 y el IC simultáneo
                                       excluye efectos >= δ: "inactivo" en el
                                       sentido de δ (equivalencia).
    INCONCLUSO ....................... el IC incluye 0 y δ: los datos no
                                       alcanzan. NO es evidencia de inactividad.
    SIN DIFERENCIA DETECTADA ......... (sin --delta) idem: ausencia de evidencia
                                       no es evidencia de ausencia; leer
                                       "efecto_max_compatible".
  "efecto_max_compatible" = mayor |Δ| dentro del IC simultáneo: la frase
  correcta para un nulo es "no hay efecto mayor que X", nunca "inactivo".

-------------------------------------------------------------------------------
6. QUÉ HACER SI...
-------------------------------------------------------------------------------
  * Cociente de varianzas máx/mín > 4: Welch ya lo maneja. No usar Dunnett ni
    ANOVA clásico. No transformar a posteriori.
  * Normalidad dudosa (p calibrado < 0.05 o puntos fuera de la banda del Q-Q):
    Welch tolera asimetría moderada, no colas pesadas. Mirar la hoja
    concordancia: si Welch y Brunner-Munzel coinciden, la conclusión es robusta;
    si discrepan, reportar el principal y declarar la discrepancia. NUNCA elegir
    el método según cuál da significativo.
  * Valores marcados: buscar causa técnica (mismo día/lote/placa). Si la
    sensibilidad cambia la conclusión, ese resultado es frágil.
  * Efecto techo/piso: el grupo no es graduable a esta concentración y su
    varianza está truncada. Usar concentraciones menores/curva.
  * Valores fuera del rango declarado (p. ej. % negativos): la variable no
    está acotada como se supuso; revisar el cálculo y no usar modelos acotados
    sin resolver eso.
  * Bloques confundidos con tratamiento: no hay análisis que lo arregle.
  * ICC alto / efecto de diseño > 1.5: el análisis por medición es
    anticonservador; reportar el análisis por medias de bloque o el modelo mixto.
  * INCONCLUSO: aumentar unidades experimentales INDEPENDIENTES (bloques, no
    mediciones dentro del mismo bloque). Ver hoja precision.

-------------------------------------------------------------------------------
USO
-------------------------------------------------------------------------------
    python welch_vs_control.py datos.xlsx
    python welch_vs_control.py datos.xlsx --delta 30 --direccion mayor --rango 0 100
    python welch_vs_control.py datos.xlsx --ajuste maxt --delta 30
    python welch_vs_control.py largo.xlsx --formato largo --col-grupo grupo \\
           --col-valor valor --col-bloque dia --delta 30

Dependencias: numpy, pandas, scipy (>= 1.11), matplotlib, openpyxl.

REFERENCIAS
  Brunner E, Munzel U (2000) Biom J 42:17-25.
  Delacre M, Lakens D, Leys C (2017) Int Rev Soc Psychol 30:92-101.
  Iglewicz B, Hoaglin DC (1993) How to Detect and Handle Outliers. ASQC.
  Lakens D (2017) Equivalence tests. Soc Psychol Personal Sci 8:355-362.
  Lazic SE (2010) The problem of pseudoreplication in neuroscientific studies.
      BMC Neurosci 11:5.
  Neubert K, Brunner E (2007) Comput Stat Data Anal 51:5192-5204.
  Rasch D, Kubinger KD, Moder K (2011) Stat Papers 52:219-231.
  Zimmerman DW (2004) Br J Math Stat Psychol 57:173-181.
"""

import argparse
import datetime
import hashlib
import platform
import sys
from itertools import combinations
from math import comb
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import scipy
from scipy import optimize, stats

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

VERSION = "2.0"
MAX_PERM_EXACTAS = 200_000      # por encima: Monte Carlo
N_PERM_MC = 100_000
GRILLA_N = [3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30]


# =============================================================================
# 0. Lectura y validación
# =============================================================================
def leer_datos(path, sheet=None, control=None, formato="ancho",
               col_grupo="grupo", col_valor="valor", col_bloque=None):
    """Lee los datos y devuelve (grupos, bloques, control).

    grupos  : dict {nombre: np.array de valores}, con el control primero.
    bloques : dict {nombre: np.array de etiquetas de bloque} o None.
    """
    p = str(path).lower()
    if p.endswith((".csv", ".tsv")):
        df = pd.read_csv(path, sep="\t" if p.endswith(".tsv") else ",")
    else:
        df = pd.read_excel(path, sheet_name=sheet if sheet is not None else 0)
    df.columns = [str(c).strip() for c in df.columns]
    df = df.loc[:, ~df.columns.str.startswith("Unnamed")]

    bloques = None
    if formato == "ancho":
        if col_bloque:
            sys.exit("ERROR: --col-bloque requiere --formato largo.")
        grupos = {}
        for col in df.columns:
            serie = df[col].dropna()
            num = pd.to_numeric(serie, errors="coerce")
            malos = serie[num.isna()]
            if len(malos):
                sys.exit(f"ERROR: la columna '{col}' tiene valores no numéricos: "
                         f"{list(malos.values)[:5]}.")
            grupos[col] = num.to_numpy(dtype=float)
        orden_original = list(df.columns)
    else:
        faltan = [c for c in (col_grupo, col_valor, col_bloque)
                  if c and c not in df.columns]
        if faltan:
            sys.exit(f"ERROR: faltan columnas {faltan}. Columnas: {list(df.columns)}")
        df = df.dropna(subset=[col_valor]).copy()
        num = pd.to_numeric(df[col_valor], errors="coerce")
        if num.isna().any():
            sys.exit(f"ERROR: '{col_valor}' tiene valores no numéricos: "
                     f"{list(df.loc[num.isna(), col_valor])[:5]}.")
        df["_v"] = num
        df["_g"] = df[col_grupo].astype(str).str.strip()
        if col_bloque:
            if df[col_bloque].isna().any():
                sys.exit("ERROR: hay mediciones sin bloque asignado.")
            df["_b"] = df[col_bloque].astype(str).str.strip()
        orden_original = list(dict.fromkeys(df["_g"]))
        grupos = {g: df.loc[df["_g"] == g, "_v"].to_numpy(float) for g in orden_original}
        if col_bloque:
            bloques = {g: df.loc[df["_g"] == g, "_b"].to_numpy(str) for g in orden_original}

    if len(grupos) < 2:
        sys.exit("ERROR: se necesitan al menos un control y un tratamiento.")
    if control is None:
        control = orden_original[0]
    if control not in grupos:
        sys.exit(f"ERROR: no encuentro el control '{control}'. Grupos: {list(grupos)}")
    for g, x in grupos.items():
        if len(x) < 3:
            sys.exit(f"ERROR: el grupo '{g}' tiene n={len(x)} (<3).")
        if np.var(x, ddof=1) == 0:
            sys.exit(f"ERROR: el grupo '{g}' tiene varianza cero (¿valores copiados?).")

    orden = [control] + [g for g in orden_original if g != control]
    grupos = {g: grupos[g] for g in orden}
    if bloques is not None:
        bloques = {g: bloques[g] for g in orden}
    return grupos, bloques, control


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# =============================================================================
# 1. Revisión de datos
# =============================================================================
def descriptivos(grupos):
    """Descriptivos por grupo. El IC95 de la media es individual (sin ajuste)."""
    filas = []
    for g, x in grupos.items():
        n, m, s = len(x), x.mean(), x.std(ddof=1)
        q = stats.t.ppf(0.975, n - 1)
        med = np.median(x)
        filas.append({"grupo": g, "n": n, "media": m, "DE": s, "EE": s / np.sqrt(n),
                      "IC95_media_inf": m - q * s / np.sqrt(n),
                      "IC95_media_sup": m + q * s / np.sqrt(n),
                      "mediana": med,
                      "MAD_escalada": 1.4826 * np.median(np.abs(x - med)),
                      "min": x.min(), "max": x.max()})
    return pd.DataFrame(filas)


def z_robusto(x):
    """z robusto = 0.6745 (x - mediana) / MAD.  Con n <= 7 la MAD es inestable:
    un grupo muy compacto da MAD diminuta y z inflados. Es una alerta, no una
    prueba (sin p ni control de multiplicidad)."""
    med = np.median(x)
    mad = np.median(np.abs(x - med))
    if mad > 0:
        return 0.6745 * (x - med) / mad
    meanad = np.mean(np.abs(x - med))          # variante para MAD = 0
    return (x - med) / (1.253314 * meanad) if meanad > 0 else np.zeros_like(x)


def revisar_outliers(grupos, umbral, bloques=None):
    filas, mascaras = [], {}
    for g, x in grupos.items():
        z = z_robusto(x)
        m = np.abs(z) > umbral
        mascaras[g] = m
        for i in np.flatnonzero(m):
            fila = {"grupo": g, "valor": x[i], "z_robusto": z[i],
                    "mediana_grupo": np.median(x)}
            if bloques is not None:
                fila["bloque"] = bloques[g][i]
            filas.append(fila)
    cols = ["grupo", "valor", "z_robusto", "mediana_grupo"] + (["bloque"] if bloques else [])
    return pd.DataFrame(filas, columns=cols), mascaras


def revisar_rango(grupos, control, lo, hi, avisos):
    """Cercanía a límites y valores fuera del rango declarado."""
    tol = 0.05 * (hi - lo)
    filas = []
    for g, x in grupos.items():
        med = np.median(x)
        fuera = np.mean((x < lo) | (x > hi))
        filas.append({"grupo": g, "mediana": med,
                      "frac_cerca_piso": np.mean(x <= lo + tol),
                      "frac_cerca_techo": np.mean(x >= hi - tol),
                      "frac_fuera_de_rango": fuera})
        if fuera > 0:
            avisos.append(f"'{g}': {fuera:.0%} de valores fuera de [{lo}, {hi}]. La "
                          "variable no está acotada como se supuso (p. ej. % negativos "
                          "por deriva/run-up): revisar su cálculo antes de usar modelos "
                          "para respuestas acotadas.")
        if g == control:
            continue
        # Un límite compartido con el control (p. ej. inactivo en el piso, igual que
        # el vehículo) no es truncamiento del efecto: solo se avisa si el control no
        # está en ese mismo límite.
        med_c = np.median(grupos[control])
        if med >= hi - tol and med_c < hi - tol:
            avisos.append(f"Efecto TECHO en '{g}' (mediana {med:.3g}): varianza truncada; "
                          "no se puede graduar su potencia frente a otros activos.")
        if med <= lo + tol and med_c > lo + tol:
            avisos.append(f"Efecto PISO en '{g}' (mediana {med:.3g}): varianza truncada.")
    return pd.DataFrame(filas)


# =============================================================================
# 2. Varianzas (descriptivo)
# =============================================================================
def analizar_varianzas(grupos, control):
    """Brown-Forsythe (Levene con mediana) global y vs. control + cocientes.
    Con n = 5-7 la potencia es muy baja: 'no rechaza' NO significa 'iguales'.
    El cociente de varianzas muestra el tamaño del problema directamente."""
    c = grupos[control]
    vc = c.var(ddof=1)
    filas = []
    for g, x in grupos.items():
        fila = {"grupo": g, "n": len(x), "varianza": x.var(ddof=1), "DE": x.std(ddof=1),
                "cociente_var_vs_control": x.var(ddof=1) / vc,
                "BF_vs_control_F": np.nan, "BF_vs_control_p": np.nan}
        if g != control:
            F, p = stats.levene(x, c, center="median")
            fila.update(BF_vs_control_F=F, BF_vs_control_p=p)
        filas.append(fila)
    tabla = pd.DataFrame(filas)
    F, p = stats.levene(*grupos.values(), center="median")
    v = tabla["varianza"]
    return tabla, {"BF_global_F": F, "BF_global_p": p,
                   "cociente_max_min": v.max() / v.min()}


def relacion_media_varianza(grupos):
    """¿La dispersión crece con la media? Informativo para PLANIFICAR una
    transformación del próximo experimento, nunca para elegirla ahora.
    Pendiente de log(DE) ~ log(media) (solo si todas las medias > 0):
      ~0 -> varianza constante; ~0.5 -> tipo Poisson (raíz); ~1 -> DE ∝ media (log)."""
    m = np.array([x.mean() for x in grupos.values()])
    s = np.array([x.std(ddof=1) for x in grupos.values()])
    rho, p = (stats.spearmanr(np.abs(m), s) if len(m) >= 4 else (np.nan, np.nan))
    pend = np.polyfit(np.log(m), np.log(s), 1)[0] if (np.all(m > 0) and len(m) >= 3) else np.nan
    return {"spearman_|media|_vs_DE": rho, "p_spearman": p,
            "pendiente_logDE_logMedia": pend,
            "nota": "Solo descriptivo. Una transformación debe pre-especificarse."}


# =============================================================================
# 3. Normalidad (con calibración Monte Carlo)
# =============================================================================
def _estandarizar(arrays):
    return np.concatenate([(x - x.mean()) / x.std(ddof=1) for x in arrays])


def analizar_normalidad(grupos, n_sim, rng):
    """Shapiro-Wilk sobre residuos estandarizados por grupo, (x - media_g)/DE_g.

    Corrección respecto de la v1: estandarizar con la DE de cada grupo fuerza
    varianza 1 y acota |r| <= (n-1)/sqrt(n): los residuos son de colas livianas
    POR CONSTRUCCIÓN y el p de Shapiro clásico es engañoso (tiende a 'pasar').
    Como esos residuos son invariantes a la media y la DE de cada grupo, su
    distribución bajo normalidad es exacta y simulable: el p CALIBRADO compara el
    W observado con W simulados con los mismos n. La banda del Q-Q se construye
    igual. Usar p_calibrado y la banda; el p clásico se informa solo como referencia.
    Per-grupo: con n = 5-7 Shapiro casi no tiene potencia; solo descriptivo.
    """
    filas = []
    for g, x in grupos.items():
        W, p = stats.shapiro(x)
        filas.append({"sobre": g, "n": len(x), "W": W, "p_clasico": p,
                      "p_calibrado": np.nan})
    resid = _estandarizar(grupos.values())
    W, p_ref = stats.shapiro(resid)
    ns = [len(x) for x in grupos.values()]
    sims = np.empty((n_sim, len(resid)))
    Wsim = np.empty(n_sim)
    for b in range(n_sim):
        r = _estandarizar([rng.standard_normal(n) for n in ns])
        Wsim[b] = stats.shapiro(r)[0]
        sims[b] = np.sort(r)
    p_cal = (np.sum(Wsim <= W) + 1) / (n_sim + 1)
    filas.append({"sobre": "RESIDUOS ESTANDARIZADOS (agrupados)", "n": len(resid),
                  "W": W, "p_clasico": p_ref, "p_calibrado": p_cal})
    ref = sims.mean(axis=0)
    banda = np.quantile(sims, [0.025, 0.975], axis=0)
    obs = np.sort(resid)
    fuera = float(np.mean((obs < banda[0]) | (obs > banda[1])))
    return (pd.DataFrame(filas),
            {"W": W, "p_clasico": p_ref, "p_calibrado": p_cal,
             "frac_fuera_banda_95": fuera},
            {"obs": obs, "ref": ref, "banda": banda})


# =============================================================================
# Utilidades de inferencia
# =============================================================================
def holm(p):
    p = np.asarray(p, dtype=float)
    m = len(p)
    adj = np.empty(m)
    acum = 0.0
    for rango, i in enumerate(np.argsort(p)):
        acum = max(acum, (m - rango) * p[i])
        adj[i] = min(1.0, acum)
    return adj


def _gl_welch(vt, nt, vc, nc):
    a, b = vt / nt, vc / nc
    return (a + b) ** 2 / (a ** 2 / (nt - 1) + b ** 2 / (nc - 1))


def _p_desde_t(t, gl, direccion):
    if direccion == "ambas":
        return 2 * stats.t.sf(np.abs(t), gl)
    if direccion == "mayor":
        return stats.t.sf(t, gl)
    return stats.t.cdf(t, gl)


def _p_delta(d, se, gl, delta, direccion):
    """Prueba de efecto mínimo.  mayor: H0 Δ <= δ;  menor: H0 Δ >= -δ;
    ambas: H0 |Δ| <= δ (unión de dos unilaterales, p = 2·min, conservador)."""
    if direccion == "mayor":
        return stats.t.sf((d - delta) / se, gl)
    if direccion == "menor":
        return stats.t.cdf((d + delta) / se, gl)
    p_sup = stats.t.sf((d - delta) / se, gl)
    p_inf = stats.t.cdf((d + delta) / se, gl)
    return np.minimum(1.0, 2 * np.minimum(p_sup, p_inf))


def _sim_t_welch(grupos, control, n_sim, rng):
    """Distribución conjunta de los t de Welch vs. control bajo H0, simulando
    normales con las varianzas observadas. Captura la correlación inducida por
    el control compartido (lo que Holm/Bonferroni ignoran)."""
    c = grupos[control]
    nc = len(c)
    Zc = rng.standard_normal((n_sim, nc)) * c.std(ddof=1)
    mc, vc = Zc.mean(1), Zc.var(1, ddof=1)
    trat = [g for g in grupos if g != control]
    T = np.empty((n_sim, len(trat)))
    for j, g in enumerate(trat):
        x = grupos[g]
        n = len(x)
        Z = rng.standard_normal((n_sim, n)) * x.std(ddof=1)
        T[:, j] = (Z.mean(1) - mc) / np.sqrt(Z.var(1, ddof=1) / n + vc / nc)
    return T


def _p_maxt(M, est):
    return np.array([(np.sum(M >= e) + 1) / (len(M) + 1) for e in est])


# =============================================================================
# 4-5. Métodos de comparación vs. control
# =============================================================================
def comp_welch(grupos, control, cfg, rng):
    """t de Welch vs. control.

    Ajuste:
      holm : p ajustados por Holm; IC simultáneos por Bonferroni. OJO: Holm es
             más potente que Bonferroni, así que un contraste puede ser
             significativo con Holm y tener IC simultáneo que toca 0 (o δ).
             Si eso ocurre, reportarlo tal cual o usar --ajuste maxt.
      maxt : max-t de un paso por simulación paramétrica (normal, varianzas
             observadas). Decisiones e IC simultáneos COINCIDEN. Aprovecha la
             correlación por el control común (análogo heterocedástico de
             Dunnett). Aproximado con n chico porque trata las DE observadas
             como verdaderas.
    Los IC son siempre bilaterales (1 - alpha); con --direccion unilateral las
    pruebas son unilaterales (algo más potentes que leer el IC).
    """
    c = grupos[control]
    nc, mc, vc = len(c), c.mean(), c.var(ddof=1)
    trat = [g for g in grupos if g != control]
    m = len(trat)
    filas = []
    for g in trat:
        x = grupos[g]
        nt, mt, vt = len(x), x.mean(), x.var(ddof=1)
        d = mt - mc
        se = np.sqrt(vt / nt + vc / nc)
        gl = _gl_welch(vt, nt, vc, nc)
        q = stats.t.ppf(1 - cfg.alpha / 2, gl)
        filas.append({"tratamiento": g, "n_trat": nt, "n_ctrl": nc,
                      "media_trat": mt, "media_ctrl": mc, "diferencia": d,
                      "EE": se, "gl": gl, "IC_ind_inf": d - q * se, "IC_ind_sup": d + q * se,
                      "t": d / se, "p_crudo": float(_p_desde_t(d / se, gl, cfg.direccion))})
    res = pd.DataFrame(filas)
    d, se, gl, t = (res[k].to_numpy() for k in ("diferencia", "EE", "gl", "t"))
    if cfg.delta is not None:
        res["p_delta_crudo"] = _p_delta(d, se, gl, cfg.delta, cfg.direccion)

    if cfg.ajuste == "holm":
        res["p_ajustado"] = holm(res["p_crudo"])
        qb = stats.t.ppf(1 - cfg.alpha / (2 * m), gl)
        res["ICsim_inf"], res["ICsim_sup"] = d - qb * se, d + qb * se
        if cfg.delta is not None:
            res["p_delta_ajustado"] = holm(res["p_delta_crudo"])
        res["ajuste"] = "Holm (IC simultáneos: Bonferroni)"
    else:
        T = _sim_t_welch(grupos, control, cfg.n_sim, rng)
        M2 = np.abs(T).max(1)
        Mdir = {"ambas": M2, "mayor": T.max(1), "menor": (-T).max(1)}[cfg.direccion]
        c2 = np.quantile(M2, 1 - cfg.alpha)
        res["ICsim_inf"], res["ICsim_sup"] = d - c2 * se, d + c2 * se
        est = {"ambas": np.abs(t), "mayor": t, "menor": -t}[cfg.direccion]
        res["p_ajustado"] = _p_maxt(Mdir, est)
        if cfg.delta is not None:
            est_d = {"ambas": (np.abs(d) - cfg.delta) / se, "mayor": (d - cfg.delta) / se,
                     "menor": (-d - cfg.delta) / se}[cfg.direccion]
            res["p_delta_ajustado"] = _p_maxt(Mdir, est_d)
        res["ajuste"] = f"max-t paramétrico Welch ({cfg.n_sim} sim.)"
    return res


def comp_dunnett(grupos, control, cfg, rng):
    """Dunnett (varianza combinada de TODOS los grupos). Válido solo si las
    varianzas son similares; con cociente máx/mín > 4 sus IC para los grupos
    dispersos son falsamente angostos. g de Hedges solo tiene sentido aquí."""
    c = grupos[control]
    nc, mc = len(c), c.mean()
    trat = [g for g in grupos if g != control]
    muestras = [grupos[g] for g in trat]
    alt = {"ambas": "two-sided", "mayor": "greater", "menor": "less"}[cfg.direccion]
    r = stats.dunnett(*muestras, control=c, alternative=alt, random_state=rng)
    r2 = r if alt == "two-sided" else stats.dunnett(*muestras, control=c, random_state=rng)
    ci = r2.confidence_interval(confidence_level=1 - cfg.alpha)
    N, k = sum(len(x) for x in grupos.values()), len(grupos)
    gl = N - k
    mse = sum((len(x) - 1) * x.var(ddof=1) for x in grupos.values()) / gl
    q = stats.t.ppf(1 - cfg.alpha / 2, gl)
    filas = []
    for i, g in enumerate(trat):
        x = grupos[g]
        nt, mt, vt = len(x), x.mean(), x.var(ddof=1)
        d = mt - mc
        se = np.sqrt(mse * (1 / nt + 1 / nc))
        sp = np.sqrt(((nt - 1) * vt + (nc - 1) * c.var(ddof=1)) / (nt + nc - 2))
        J = 1 - 3 / (4 * (nt + nc) - 9)
        filas.append({"tratamiento": g, "n_trat": nt, "n_ctrl": nc,
                      "media_trat": mt, "media_ctrl": mc, "diferencia": d, "EE": se,
                      "gl": gl, "IC_ind_inf": d - q * se, "IC_ind_sup": d + q * se,
                      "t": d / se, "p_crudo": float(_p_desde_t(d / se, gl, cfg.direccion)),
                      "p_ajustado": r.pvalue[i],
                      "ICsim_inf": ci.low[i], "ICsim_sup": ci.high[i],
                      "g_Hedges": J * d / sp})
    res = pd.DataFrame(filas)
    if cfg.delta is not None:
        res["p_delta_crudo"] = _p_delta(res["diferencia"].to_numpy(), res["EE"].to_numpy(),
                                        gl, cfg.delta, cfg.direccion)
        res["p_delta_ajustado"] = holm(res["p_delta_crudo"])
    res["ajuste"] = "Dunnett (prueba contra δ: Holm)"
    return res


def _bm(x, y):
    """Brunner-Munzel; x = control, y = tratado. Devuelve W, gl, p^, EE(p^).
    p^ = P(Ctrl < Trat) + 0.5 P(empate). W > 0 si el tratado tiende a ser mayor."""
    nx, ny = len(x), len(y)
    rc = stats.rankdata(np.concatenate([x, y]))
    rcx, rcy = rc[:nx], rc[nx:]
    rx, ry = stats.rankdata(x), stats.rankdata(y)
    mx, my = rcx.mean(), rcy.mean()
    Sx = ((rcx - rx - mx + (nx + 1) / 2) ** 2).sum() / (nx - 1)
    Sy = ((rcy - ry - my + (ny + 1) / 2) ** 2).sum() / (ny - 1)
    den = nx * Sx + ny * Sy
    phat = (my - (ny + 1) / 2) / nx
    num = nx * ny * (phat - 0.5)
    if den <= 1e-12:                              # separación completa
        W = np.sign(num) * np.inf if num != 0 else 0.0
        gl = np.nan
    else:
        W = num / np.sqrt(den)
        a, b = (nx * Sx) ** 2 / (ny - 1), (ny * Sy) ** 2 / (nx - 1)
        gl = den ** 2 / (a + b) if (a + b) > 0 else np.nan
    return W, gl, phat, np.sqrt(den) / (nx * ny)


def _bm_perm_p(x, y, rng, direccion):
    """p por permutación del estadístico studentizado (Neubert & Brunner 2007)."""
    f = {"ambas": abs, "mayor": lambda w: w, "menor": lambda w: -w}[direccion]
    W_obs = f(_bm(x, y)[0])
    z = np.concatenate([x, y])
    N, nx = len(z), len(x)
    total = comb(N, nx)
    tol = 1 - 1e-10 if W_obs >= 0 else 1 + 1e-10
    umbral = W_obs * tol
    if total <= MAX_PERM_EXACTAS:
        cuenta = 0
        mask = np.zeros(N, dtype=bool)
        for idx in combinations(range(N), nx):
            mask[:] = False
            mask[list(idx)] = True
            if f(_bm(z[mask], z[~mask])[0]) >= umbral:
                cuenta += 1
        return cuenta / total, "exacta", (2 if direccion == "ambas" else 1) / total
    cuenta = 0
    for _ in range(N_PERM_MC):
        perm = rng.permutation(z)
        if f(_bm(perm[:nx], perm[nx:])[0]) >= umbral:
            cuenta += 1
    return (cuenta + 1) / (N_PERM_MC + 1), f"Monte Carlo ({N_PERM_MC})", 1 / (N_PERM_MC + 1)


def comp_bm(grupos, control, cfg, rng):
    """Brunner-Munzel vs. control con p por permutación + Holm.
    Responde OTRA pregunta que Welch: dominancia estocástica (p^ ≠ 0.5), no
    diferencia de medias; δ no aplica en esta escala. IC de p^ asintóticos
    (aproximados con n < 10; no estimables con separación completa)."""
    c = grupos[control]
    filas = []
    for g in [g for g in grupos if g != control]:
        x = grupos[g]
        W, gl, ph, se = _bm(c, x)
        p, tipo, pmin = _bm_perm_p(c, x, rng, cfg.direccion)
        if np.isfinite(gl) and se > 0:
            q = stats.t.ppf(1 - cfg.alpha / 2, gl)
            lo, hi = max(0.0, ph - q * se), min(1.0, ph + q * se)
        else:
            lo = hi = np.nan
        filas.append({"tratamiento": g, "n_trat": len(x), "n_ctrl": len(c),
                      "mediana_trat": np.median(x), "mediana_ctrl": np.median(c),
                      "dif_medianas": np.median(x) - np.median(c), "p_hat": ph,
                      "IC_phat_inf": lo, "IC_phat_sup": hi, "W": W, "gl": gl,
                      "p_crudo": p, "p_min_alcanzable": pmin, "permutacion": tipo})
    res = pd.DataFrame(filas)
    res["p_ajustado"] = holm(res["p_crudo"])
    res["ajuste"] = "Holm"
    return res


def _despreciable(lo, hi, delta, direccion):
    if direccion == "ambas":
        return (lo > -delta) and (hi < delta)
    if direccion == "mayor":
        return hi < delta
    return lo > -delta


def clasificar(res, cfg):
    """Asigna la categoría interpretativa (ver sección 5 del encabezado)."""
    out, maxc = [], []
    bm = "p_hat" in res
    for _, r in res.iterrows():
        dist = r["p_ajustado"] < cfg.alpha
        if bm:
            out.append("DOMINANCIA ESTOCÁSTICA (p^ ≠ 0.5)" if dist
                       else "SIN DIFERENCIA DETECTADA")
            maxc.append(np.nan)
            continue
        maxc.append(max(abs(r["ICsim_inf"]), abs(r["ICsim_sup"])))
        if cfg.delta is None:
            out.append("DISTINTO DEL CONTROL" if dist else "SIN DIFERENCIA DETECTADA")
            continue
        rel = r["p_delta_ajustado"] < cfg.alpha
        desp = _despreciable(r["ICsim_inf"], r["ICsim_sup"], cfg.delta, cfg.direccion)
        if rel:
            out.append("RELEVANTE (efecto > δ)")
        elif dist and desp:
            out.append("DISTINTO PERO DESPRECIABLE (< δ)")
        elif dist:
            out.append("DISTINTO; RELEVANCIA NO ESTABLECIDA")
        elif desp:
            out.append("DESPRECIABLE (IC simultáneo dentro de δ)")
        else:
            out.append("INCONCLUSO (IC incluye 0 y δ)")
    res = res.copy()
    res["signif"] = res["p_ajustado"] < cfg.alpha
    if not bm:
        res["efecto_max_compatible"] = maxc
    res["clasificacion"] = out
    return res


METODOS = {"welch": comp_welch, "student": comp_dunnett, "bm": comp_bm}
NOMBRES = {"welch": "t de Welch", "student": "Dunnett",
           "bm": "Brunner-Munzel (permutación) + Holm"}


def comparar(grupos, control, metodo, cfg, rng):
    return clasificar(METODOS[metodo](grupos, control, cfg, rng), cfg)


# =============================================================================
# 6. Ómnibus (informativo)
# =============================================================================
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
    """Ómnibus del mismo tipo que el método. NO condiciona las comparaciones."""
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


# =============================================================================
# 7. Sensibilidad y concordancia
# =============================================================================
def sensibilidad_outliers(grupos, control, mascaras, metodo, cfg, principal, rng, avisos):
    """Repite el análisis principal sin los valores marcados."""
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
    sens = comparar(g2, control, metodo, cfg, rng)
    ef = "diferencia" if "diferencia" in principal else "p_hat"
    out = pd.DataFrame({
        "tratamiento": principal["tratamiento"],
        "excluidos_trat": [int(mascaras[g].sum()) for g in principal["tratamiento"]],
        "excluidos_ctrl": int(mascaras[control].sum()),
        f"{ef}_principal": principal[ef], f"{ef}_sensib": sens[ef],
        "p_ajustado_principal": principal["p_ajustado"],
        "p_ajustado_sensib": sens["p_ajustado"],
        "clasif_principal": principal["clasificacion"],
        "clasif_sensib": sens["clasificacion"]})
    out["cambia_conclusion"] = out["clasif_principal"] != out["clasif_sensib"]
    return out


def concordancia(resultados):
    """Conclusión (H0: Δ = 0) con cada método. Es SENSIBILIDAD: si discrepan,
    se reporta el principal y se declara la discrepancia; no se elige el método."""
    claves = list(resultados)
    base = resultados[claves[0]][["tratamiento"]].copy()
    for m in claves:
        base[f"p_aj_{m}"] = resultados[m]["p_ajustado"].to_numpy()
        base[f"signif_{m}"] = resultados[m]["signif"].to_numpy()
    cols = [c for c in base if c.startswith("signif_")]
    base["concordante"] = base[cols].nunique(axis=1) == 1
    return base


# =============================================================================
# 8. Bloques / agrupamiento
# =============================================================================
def analizar_bloques(grupos, bloques, control, avisos):
    """Tabla de diseño, chequeo de confusión, ICC y efecto de diseño.

    ICC: estimador de momentos (ANOVA de un factor) sobre residuos dentro de
    grupo (x - media_g) agrupados por bloque. Descriptivo y muy impreciso con
    pocos bloques; un ICC ~ 0 con 3 bloques NO demuestra independencia.
    """
    largo = pd.DataFrame([{"grupo": g, "bloque": b, "valor": v,
                           "resid": v - grupos[g].mean()}
                          for g in grupos for v, b in zip(grupos[g], bloques[g])])
    tabla = pd.crosstab(largo["grupo"], largo["bloque"]).reindex(list(grupos))
    bl_ctrl = set(bloques[control])
    filas = []
    for g in grupos:
        bg = set(bloques[g])
        filas.append({"grupo": g, "n": len(grupos[g]), "n_bloques": len(bg),
                      "bloques_compartidos_con_control": len(bg & bl_ctrl),
                      "mediciones_por_bloque_media": len(grupos[g]) / len(bg)})
        if g == control:
            continue
        if not bg & bl_ctrl:
            avisos.append(f"CONFUSIÓN: '{g}' nunca se midió en un bloque con control. "
                          "Su diferencia con el control incluye el efecto de bloque; "
                          "ningún análisis lo separa.")
        if len(bg) < 3:
            avisos.append(f"'{g}' está en {len(bg)} bloque(s): el análisis con el bloque "
                          "como unidad experimental no es posible para ese grupo.")
    sin_ctrl = [b for b in tabla.columns if b not in bl_ctrl]
    if sin_ctrl:
        avisos.append(f"Bloques sin control: {sin_ctrl}. El control debe medirse en "
                      "TODOS los bloques (intercalado).")
    resumen = pd.DataFrame(filas)

    k = largo["bloque"].nunique()
    icc = np.nan
    if k >= 2:
        N = len(largo)
        gb = largo.groupby("bloque")["resid"]
        nb, mb = gb.size(), gb.mean()
        gm = largo["resid"].mean()
        msb = (nb * (mb - gm) ** 2).sum() / (k - 1)
        msw = ((largo["resid"] - largo["bloque"].map(mb)) ** 2).sum() / (N - k)
        n0 = (N - (nb ** 2).sum() / N) / (k - 1)
        icc = max(0.0, (msb - msw) / (msb + (n0 - 1) * msw)) if msb + (n0 - 1) * msw > 0 else np.nan
    mbar = largo.groupby(["grupo", "bloque"]).size().mean()
    deff = 1 + (mbar - 1) * icc if np.isfinite(icc) else np.nan
    glob = {"n_bloques": k, "ICC_aprox": icc,
            "mediciones_por_celda_grupo_bloque": mbar, "efecto_de_diseno": deff}
    if k < 5:
        avisos.append(f"Solo {k} bloques: el ICC está muy mal estimado y un modelo mixto "
                      "no podrá estimar bien la varianza entre bloques.")
    if np.isfinite(deff) and deff > 1.5:
        avisos.append(f"Efecto de diseño ≈ {deff:.2f}: el análisis por medición es "
                      "anticonservador. Priorizar el análisis por medias de bloque o "
                      "un modelo mixto.")
    return tabla, resumen, glob, largo


def medias_por_bloque(grupos, bloques):
    return {g: pd.Series(grupos[g]).groupby(bloques[g]).mean().to_numpy()
            for g in grupos}


# =============================================================================
# 9. Precisión prospectiva
# =============================================================================
def _mde(se, gl, alfa_c, potencia, colas):
    tcrit = stats.t.ppf(1 - alfa_c / colas, gl)
    ncp = optimize.brentq(lambda d: stats.nct.sf(tcrit, gl, d) - potencia, 0, 200)
    return ncp * se


def precision(grupos, control, cfg):
    """Diferencia mínima detectable (MDE) con la potencia pedida, n igual por
    grupo, t de Welch con alfa/m (primer paso de Holm: conservador).

    DE_obs : DE observadas (optimista: con n = 5 la DE puede estar muy
             subestimada). DE_cons: límite superior 80 % de la DE (planificar con
             esta). Si se usa --delta, la prueba contra δ necesita Δ >= δ + MDE.
    Supone independencia: con agrupamiento, multiplicar n por el efecto de
    diseño (y aumentar BLOQUES, no mediciones por bloque).
    """
    m = len(grupos) - 1
    colas = 2 if cfg.direccion == "ambas" else 1
    a = cfg.alpha / m

    def de_cons(x):
        n = len(x)
        return x.std(ddof=1) * np.sqrt((n - 1) / stats.chi2.ppf(0.20, n - 1))

    c = grupos[control]
    filas = []
    for g in [g for g in grupos if g != control]:
        x = grupos[g]
        for etq, st, sc in (("obs", x.std(ddof=1), c.std(ddof=1)),
                            ("cons", de_cons(x), de_cons(c))):
            for n in GRILLA_N:
                se = np.sqrt(st ** 2 / n + sc ** 2 / n)
                gl = _gl_welch(st ** 2, n, sc ** 2, n)
                filas.append({"tratamiento": g, "DE_tipo": etq, "DE_trat": st,
                              "DE_ctrl": sc, "n_por_grupo": n,
                              "MDE": _mde(se, gl, a, cfg.potencia, colas)})
    t = pd.DataFrame(filas)
    if cfg.delta is not None:
        t["Delta_necesario_para_superar_delta"] = t["MDE"] + cfg.delta
    return t


# =============================================================================
# 10. Gráficos
# =============================================================================
def _guardar(fig, ruta):
    fig.tight_layout()
    fig.savefig(ruta, dpi=200)
    plt.close(fig)


def graf_datos(grupos, mascaras, bloques, ruta):
    rng = np.random.default_rng(0)
    fig, ax = plt.subplots(figsize=(1.6 + 0.95 * len(grupos), 4.8))
    if bloques is not None:
        todos = sorted(set(np.concatenate(list(bloques.values()))))
        cmap = plt.get_cmap("tab20")
        color_b = {b: cmap(i % 20) for i, b in enumerate(todos)}
    for i, (g, x) in enumerate(grupos.items()):
        jit = rng.uniform(-0.12, 0.12, len(x))
        m = mascaras[g]
        if bloques is None:
            cols = ["0.45" if i == 0 else "#2a6f97"] * len(x)
        else:
            cols = [color_b[b] for b in bloques[g]]
        for j in range(len(x)):
            ax.scatter(i + jit[j], x[j], s=46 if m[j] else 24,
                       marker="x" if m[j] else "o", color="#c0392b" if m[j] else cols[j],
                       alpha=0.9, zorder=4 if m[j] else 3)
        ax.errorbar(i + 0.3, x.mean(), yerr=x.std(ddof=1), fmt="_", color="k",
                    capsize=4, markersize=12, zorder=5)
    if bloques is not None:
        for b, col in color_b.items():
            ax.scatter([], [], color=col, s=24, label=f"bloque {b}")
        ax.legend(frameon=False, fontsize=7, loc="center left", bbox_to_anchor=(1, 0.5))
    ax.set_xticks(range(len(grupos)))
    ax.set_xticklabels(list(grupos), rotation=45, ha="right")
    ax.set_ylabel("valor")
    ax.set_title("Datos crudos (media ± DE; x roja = marcado)")
    ax.spines[["top", "right"]].set_visible(False)
    _guardar(fig, ruta)


def graf_qq(qq, p_cal, ruta):
    fig, ax = plt.subplots(figsize=(4.8, 4.8))
    ax.fill_between(qq["ref"], qq["banda"][0], qq["banda"][1], color="0.85",
                    label="banda 95 % bajo normalidad")
    ax.plot(qq["ref"], qq["ref"], color="0.5", lw=1)
    ax.plot(qq["ref"], qq["obs"], "o", ms=4, color="#2a6f97")
    ax.set_xlabel("cuantil esperado (simulado con los mismos n)")
    ax.set_ylabel("residuo estandarizado observado")
    ax.set_title(f"Q-Q calibrado (p calibrado = {p_cal:.3g})")
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    _guardar(fig, ruta)


def graf_residuos(grupos, ruta):
    rng = np.random.default_rng(1)
    medias = np.array([x.mean() for x in grupos.values()])
    des = np.array([x.std(ddof=1) for x in grupos.values()])
    ancho = 0.01 * (np.ptp(medias) or 1)
    fig, axs = plt.subplots(1, 2, figsize=(10, 4.2))
    for g, x in grupos.items():
        axs[0].scatter(x.mean() + rng.uniform(-ancho, ancho, len(x)), x - x.mean(), s=18)
    axs[0].axhline(0, color="0.5", lw=1)
    axs[0].set_xlabel("media del grupo")
    axs[0].set_ylabel("residuo crudo (x - media)")
    axs[0].set_title("Residuos vs. ajustados: ¿embudo = heterocedasticidad?")
    axs[1].scatter(np.abs(medias), des, color="#2a6f97")
    for g, mx, s in zip(grupos, np.abs(medias), des):
        axs[1].annotate(g, (mx, s), fontsize=7, xytext=(3, 3), textcoords="offset points")
    axs[1].set_xlabel("|media|")
    axs[1].set_ylabel("DE")
    axs[1].set_title("Relación media-dispersión (planificación)")
    for a in axs:
        a.spines[["top", "right"]].set_visible(False)
    _guardar(fig, ruta)


def graf_estimaciones(res, cfg, titulo, ruta):
    y = np.arange(len(res))[::-1]
    fig, ax = plt.subplots(figsize=(6.8, 0.55 * len(res) + 1.6))
    if "p_hat" in res:
        ax.hlines(y, res["IC_phat_inf"], res["IC_phat_sup"], color="#2a6f97", lw=3,
                  label="IC asintótico de p^")
        ax.plot(res["p_hat"], y, "o", color="k")
        ax.axvline(0.5, color="0.4", lw=1, ls="--")
        ax.set_xlabel("p^ = P(Trat > Ctrl)")
        ax.set_xlim(-0.02, 1.02)
    else:
        ax.hlines(y, res["ICsim_inf"], res["ICsim_sup"], color="0.6", lw=1.3,
                  label="IC simultáneo")
        ax.hlines(y, res["IC_ind_inf"], res["IC_ind_sup"], color="#2a6f97", lw=3.5,
                  label="IC individual")
        ax.plot(res["diferencia"], y, "o", color="k", zorder=3)
        ax.axvline(0, color="0.4", lw=1)
        if cfg.delta is not None:
            lados = {"ambas": (-cfg.delta, cfg.delta), "mayor": (cfg.delta,),
                     "menor": (-cfg.delta,)}[cfg.direccion]
            for i, v in enumerate(lados):
                ax.axvline(v, color="#c0392b", lw=1, ls="--",
                           label="± δ" if i == 0 else None)
        ax.set_xlabel("diferencia vs. control (unidades de la respuesta)")
    ax.set_yticks(y)
    ax.set_yticklabels(res["tratamiento"])
    ax.set_title(titulo, fontsize=10)
    ax.legend(frameon=False, fontsize=8, loc="best")
    ax.spines[["top", "right"]].set_visible(False)
    _guardar(fig, ruta)


def graf_bloques(largo, control, ruta):
    piv = largo.groupby(["grupo", "bloque"])["valor"].mean().unstack()
    piv = piv.reindex(list(dict.fromkeys(largo["grupo"])))
    fig, ax = plt.subplots(figsize=(1.5 + 0.7 * piv.shape[1], 4.5))
    xs = np.arange(piv.shape[1])
    for g in piv.index:
        ax.plot(xs, piv.loc[g].to_numpy(), marker="o",
                lw=2.8 if g == control else 1.2, color="k" if g == control else None,
                label=g)
    ax.set_xticks(xs)
    ax.set_xticklabels(piv.columns, rotation=45, ha="right")
    ax.set_xlabel("bloque")
    ax.set_ylabel("media por bloque")
    ax.set_title("Medias por bloque: líneas paralelas = efecto de bloque aditivo")
    ax.legend(frameon=False, fontsize=7, loc="center left", bbox_to_anchor=(1, 0.5))
    ax.spines[["top", "right"]].set_visible(False)
    _guardar(fig, ruta)


def graf_precision(prec, cfg, ruta):
    fig, ax = plt.subplots(figsize=(7, 4.5))
    cmap = plt.get_cmap("tab10")
    for i, (g, d) in enumerate(prec.groupby("tratamiento", sort=False)):
        for etq, ls in (("obs", "-"), ("cons", "--")):
            s = d[d["DE_tipo"] == etq]
            ax.plot(s["n_por_grupo"], s["MDE"], ls, color=cmap(i % 10),
                    label=g if etq == "obs" else None)
    if cfg.delta is not None:
        ax.axhline(cfg.delta, color="#c0392b", lw=1, ls=":", label="δ")
    ax.set_xlabel("n independientes por grupo")
    ax.set_ylabel(f"MDE ({cfg.potencia:.0%} potencia)")
    ax.set_title("Precisión prospectiva (— DE obs., -- DE conservadora)", fontsize=10)
    ax.legend(frameon=False, fontsize=7, loc="center left", bbox_to_anchor=(1, 0.5))
    ax.spines[["top", "right"]].set_visible(False)
    _guardar(fig, ruta)


# =============================================================================
# 11. Documentación de salida
# =============================================================================
LEEME = [
    ("metodo", "Configuración, versiones, hash del archivo de entrada.",
     "Pegar en el registro del análisis. El hash prueba qué datos se analizaron."),
    ("comparaciones", "Análisis PRINCIPAL (pre-especificado).",
     "diferencia = Δ en unidades de Y. IC_ind: individual; ICsim: simultáneo "
     "(familia). p_ajustado: H0 Δ=0. p_delta_ajustado: H0 efecto <= δ. "
     "clasificacion: ver encabezado del script. efecto_max_compatible: "
     "'no hay efecto mayor que X' a nivel de familia."),
    ("concordancia", "Conclusión H0: Δ=0 con Welch, Dunnett y Brunner-Munzel.",
     "Sensibilidad. Concordante = robusto al método. Discordante = declararlo; "
     "NUNCA elegir el método por significancia."),
    ("sensib_outliers", "Principal repetido sin valores marcados.",
     "cambia_conclusion = TRUE -> resultado frágil. No reportar la versión sin "
     "marcados salvo causa técnica documentada."),
    ("bloque_tabla / bloque_resumen / bloque_global", "Diseño grupo x bloque, ICC, efecto de diseño.",
     "Celdas vacías del control o grupos sin bloques compartidos = confusión. "
     "Efecto de diseño > 1.5 = análisis por medición anticonservador."),
    ("comparaciones_medias_bloque", "Principal con el bloque como unidad experimental.",
     "Conservador pero honesto ante pseudorreplicación. Si difiere del principal, "
     "la conclusión depende de suponer independencia."),
    ("omnibus", "ANOVA del mismo tipo.", "Informativo; no condiciona nada."),
    ("varianzas / varianzas_global", "Brown-Forsythe y cocientes.",
     "Mirar cocientes; p no significativo no implica igualdad con n chico."),
    ("relacion_media_var", "DE vs. media.", "Para planificar una transformación futura."),
    ("normalidad", "Shapiro: p_clasico y p_calibrado.",
     "Usar p_calibrado (corrige colas livianas artificiales). Per-grupo: solo descriptivo."),
    ("outliers", "Valores con |z robusto| > umbral.", "Alerta, no prueba."),
    ("rango", "Cercanía a límites, fuera de rango.", "Techo/piso = no graduable."),
    ("precision", "MDE prospectiva por n.",
     "Planificar con DE_cons. Es para el PRÓXIMO experimento, no potencia post hoc."),
    ("descriptivos", "Media, DE, IC95 de la media, mediana, MAD.", ""),
    ("advertencias", "Todo lo que requiere atención antes de reportar.", "Leer siempre."),
]

CHECKLIST = """
LISTA DE VERIFICACIÓN ANTES DE REPORTAR
 [ ] ¿Qué es una 'n'? ¿Mediciones independientes o dentro de un mismo día/lote?
 [ ] ¿Cada tratamiento comparte bloques con el control? (tabla de diseño)
 [ ] ¿Método, familia, δ, dirección y exclusiones se fijaron ANTES de ver los datos?
 [ ] ¿δ está justificado (relevancia biológica y ruido del ensayo)?
 [ ] ¿Las exclusiones obedecen a criterios técnicos documentados, no a z robusto?
 [ ] ¿La conclusión es estable en: sensibilidad sin marcados, concordancia de
     métodos y (si hay bloques) análisis por medias de bloque?
 [ ] ¿Algún grupo en techo/piso? -> no graduable a esta concentración.
 [ ] Nulos reportados como 'no hay efecto mayor que X', no como 'inactivo'.
 [ ] Ninguna afirmación de potencia, orden de potencia ni selectividad con una
     sola concentración.
 [ ] Protocolo de medición reportado (define el estimando).
"""


def escribir_interpretacion(ruta, comp, cfg, nombre, control, avisos, extras):
    P = round(100 * (1 - cfg.alpha))
    lin = [f"INTERPRETACIÓN AUTOMÁTICA - {nombre} vs. '{control}'",
           f"alpha = {cfg.alpha} | dirección = {cfg.direccion} | "
           f"δ = {cfg.delta if cfg.delta is not None else 'no definido'}", ""]
    if cfg.delta is None:
        lin.append("Sin δ solo se distingue 'distinto de 0' vs. 'no detectado'. Para "
                   "decidir relevancia (cribado), definir δ ANTES de ver los datos.\n")
    for _, r in comp.iterrows():
        if "p_hat" in comp:
            lin.append(f"- {r['tratamiento']}: p^ = {r['p_hat']:.3f} "
                       f"[IC{P} {r['IC_phat_inf']:.3f}, {r['IC_phat_sup']:.3f}], "
                       f"p ajustado = {r['p_ajustado']:.3g} -> {r['clasificacion']}.")
        else:
            lin.append(f"- {r['tratamiento']}: Δ = {r['diferencia']:.3g} "
                       f"[IC{P} individual {r['IC_ind_inf']:.3g}, {r['IC_ind_sup']:.3g}; "
                       f"simultáneo {r['ICsim_inf']:.3g}, {r['ICsim_sup']:.3g}], "
                       f"p ajustado = {r['p_ajustado']:.3g} -> {r['clasificacion']}. "
                       f"A nivel de familia, |Δ| <= {r['efecto_max_compatible']:.3g}.")
    lin += [""] + extras
    if avisos:
        lin += ["", "ADVERTENCIAS"] + [f" - {a}" for a in avisos]
    lin.append(CHECKLIST)
    Path(ruta).write_text("\n".join(lin), encoding="utf-8")


# =============================================================================
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("archivo", help=".xlsx, .csv o .tsv")
    ap.add_argument("--formato", choices=["ancho", "largo"], default="ancho")
    ap.add_argument("--col-grupo", default="grupo")
    ap.add_argument("--col-valor", default="valor")
    ap.add_argument("--col-bloque", default=None,
                    help="columna de día/lote/placa (solo formato largo)")
    ap.add_argument("--control", default=None, help="grupo control (defecto: el primero)")
    ap.add_argument("--sheet", default=None)
    ap.add_argument("--metodo", choices=["welch", "student", "bm", "auto"], default="welch",
                    help="análisis PRINCIPAL; pre-especificarlo (defecto: welch)")
    ap.add_argument("--ajuste", choices=["holm", "maxt"], default="holm",
                    help="multiplicidad para welch (defecto: holm)")
    ap.add_argument("--delta", type=float, default=None,
                    help="efecto mínimo de interés, en unidades de la respuesta")
    ap.add_argument("--direccion", choices=["ambas", "mayor", "menor"], default="ambas",
                    help="unilateral solo si se pre-especificó (mayor: trat > control)")
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--alpha-diag", type=float, default=0.05,
                    help="umbral de diagnósticos (solo para --metodo auto)")
    ap.add_argument("--z-outlier", type=float, default=3.5)
    ap.add_argument("--rango", type=float, nargs=2, metavar=("MIN", "MAX"), default=None)
    ap.add_argument("--potencia", type=float, default=0.80)
    ap.add_argument("--n-sim", type=int, default=20000, help="simulaciones max-t")
    ap.add_argument("--n-sim-normalidad", type=int, default=4000)
    ap.add_argument("--sin-concordancia", action="store_true",
                    help="no correr los métodos alternativos (ahorra tiempo con n grande)")
    ap.add_argument("--semilla", type=int, default=12345)
    ap.add_argument("--outdir", default=None)
    a = ap.parse_args()

    if a.delta is not None and a.delta <= 0:
        sys.exit("ERROR: --delta debe ser positivo (magnitud); la dirección va en --direccion.")
    path = Path(a.archivo)
    outdir = Path(a.outdir) if a.outdir else path.parent
    outdir.mkdir(parents=True, exist_ok=True)
    stem = path.stem
    rng = np.random.default_rng(a.semilla)
    cfg = SimpleNamespace(alpha=a.alpha, delta=a.delta, direccion=a.direccion,
                          ajuste=a.ajuste, n_sim=a.n_sim, potencia=a.potencia)
    avisos, extras = [], []

    # ---- 0-1. Datos
    grupos, bloques, control = leer_datos(path, a.sheet, a.control, a.formato,
                                          a.col_grupo, a.col_valor, a.col_bloque)
    desc = descriptivos(grupos)
    outl, mascaras = revisar_outliers(grupos, a.z_outlier, bloques)
    rango = revisar_rango(grupos, control, *a.rango, avisos) if a.rango else None
    if min(len(x) for x in grupos.values()) < 5:
        avisos.append("Algún grupo tiene n < 5: los diagnósticos son casi ciegos y solo "
                      "efectos muy grandes son detectables.")

    # ---- 2-3. Diagnósticos
    var_tab, var_glob = analizar_varianzas(grupos, control)
    mv = relacion_media_varianza(grupos)
    norm_tab, norm_glob, qq = analizar_normalidad(grupos, a.n_sim_normalidad, rng)
    if norm_glob["p_calibrado"] < 0.05:
        avisos.append(f"Normalidad dudosa (p calibrado = {norm_glob['p_calibrado']:.3g}). "
                      "Mirar Q-Q y la hoja concordancia; no cambiar el método principal.")

    # ---- 4. Método
    if a.metodo == "auto":
        normal = norm_glob["p_calibrado"] >= a.alpha_diag
        homo = var_glob["BF_global_p"] >= a.alpha_diag
        metodo = "bm" if not normal else ("student" if homo else "welch")
        razon = (f"auto: Shapiro calibrado p={norm_glob['p_calibrado']:.3g}; "
                 f"Brown-Forsythe p={var_glob['BF_global_p']:.3g} -> {metodo}")
        avisos.append("Método elegido por pretests (dos etapas): error tipo I no "
                      "nominal (Zimmerman 2004; Rasch et al. 2011). No recomendado como "
                      "análisis principal; con n < 10 los pretests casi no tienen potencia.")
    else:
        metodo, razon = a.metodo, f"pre-especificado: {a.metodo}"
    nombre = NOMBRES[metodo] + (f" + {a.ajuste}" if metodo == "welch" else "")
    if a.ajuste == "maxt" and metodo != "welch":
        avisos.append("--ajuste maxt solo aplica a welch; ignorado.")
    if a.delta is not None and metodo == "bm":
        avisos.append("δ no aplica a Brunner-Munzel (escala p^); las categorías de "
                      "relevancia se informan solo para métodos de diferencia de medias.")
    if a.direccion != "ambas":
        avisos.append(f"Pruebas unilaterales ({a.direccion}): válidas solo si la "
                      "dirección se fijó antes de ver los datos.")

    # ---- 5. Comparaciones (principal + alternativas para concordancia)
    resultados = {metodo: comparar(grupos, control, metodo, cfg, rng)}
    if not a.sin_concordancia:
        for m in ("welch", "student", "bm"):
            if m not in resultados:
                resultados[m] = comparar(grupos, control, m, cfg, rng)
    comp = resultados[metodo]
    conc = concordancia(resultados) if len(resultados) > 1 else None
    if conc is not None and not conc["concordante"].all():
        avisos.append("La conclusión (H0: Δ=0) DEPENDE DEL MÉTODO en: " +
                      ", ".join(conc.loc[~conc["concordante"], "tratamiento"]) +
                      ". Reportar el principal y declararlo.")
    if metodo == "welch" and a.ajuste == "holm":
        dis = comp[(comp["p_ajustado"] < a.alpha) &
                   (comp["ICsim_inf"] <= 0) & (comp["ICsim_sup"] >= 0)]
        if len(dis):
            avisos.append("Holm declara significativo pero el IC simultáneo "
                          "(Bonferroni) incluye 0 en: " + ", ".join(dis["tratamiento"]) +
                          ". Consecuencia de que Holm es más potente; usar --ajuste maxt "
                          "para decisiones e IC coherentes.")

    omni = omnibus(grupos, metodo)
    sens = sensibilidad_outliers(grupos, control, mascaras, metodo, cfg, comp, rng, avisos)

    # ---- 8. Bloques
    bl = None
    if bloques is not None:
        bl_tab, bl_res, bl_glob, largo = analizar_bloques(grupos, bloques, control, avisos)
        gmb = medias_por_bloque(grupos, bloques)
        comp_mb = None
        if all(len(v) >= 3 and np.var(v, ddof=1) > 0 for v in gmb.values()):
            comp_mb = comparar(gmb, control, metodo, cfg, rng)
            cambia = comp_mb["clasificacion"].to_numpy() != comp["clasificacion"].to_numpy()
            if cambia.any():
                avisos.append("Con el bloque como unidad experimental cambia la conclusión "
                              "en: " + ", ".join(comp.loc[cambia, "tratamiento"]) +
                              ". El resultado principal depende de suponer independencia.")
        else:
            avisos.append("No todos los grupos tienen >= 3 bloques con variabilidad: no se "
                          "pudo repetir el análisis sobre medias de bloque.")
        bl = (bl_tab, bl_res, bl_glob, largo, comp_mb)
        extras.append(f"Bloques: {bl_glob['n_bloques']} | ICC ≈ {bl_glob['ICC_aprox']:.3g} | "
                      f"efecto de diseño ≈ {bl_glob['efecto_de_diseno']:.3g}")
    else:
        avisos.append("Sin información de bloque: se supone que cada medición es una "
                      "unidad experimental independiente. Es el supuesto más influyente y "
                      "no fue verificado.")

    # ---- 9. Precisión
    prec = precision(grupos, control, cfg)

    # ---- más avisos
    if metodo == "student" and var_glob["cociente_max_min"] > 4:
        avisos.append(f"Dunnett con cociente de varianzas máx/mín = "
                      f"{var_glob['cociente_max_min']:.3g} (>4): IC falsamente angostos "
                      "para los grupos dispersos. Usar welch.")
    if metodo == "bm" and (comp["p_min_alcanzable"] * len(comp) > a.alpha).any():
        avisos.append("Con estos n, algún p de permutación no puede llegar a significancia "
                      "tras Holm aunque la separación sea completa.")
    if len(outl):
        avisos.append(f"{len(outl)} valor(es) marcado(s): buscar causa técnica común "
                      "(día/lote/placa). No se excluyeron.")
    if sens is not None and sens["cambia_conclusion"].any():
        avisos.append("La conclusión CAMBIA sin los valores marcados en: " +
                      ", ".join(sens.loc[sens["cambia_conclusion"], "tratamiento"]) +
                      " (resultado frágil).")
    if a.delta is None:
        avisos.append("Sin --delta: no se puede distinguir 'inactivo' de 'inconcluso' ni "
                      "decidir relevancia.")

    # ---- Salida en pantalla
    pd.set_option("display.width", 240)
    pd.set_option("display.max_columns", 50)
    pd.set_option("display.float_format", lambda v: f"{v:.4g}")
    sec = lambda t: print(f"\n== {t} ==")
    print(f"\nwelch_vs_control v{VERSION} | control: {control} | tratamientos: "
          f"{len(grupos) - 1} | principal: {nombre}\nElección: {razon}")
    sec("1. Descriptivos");  print(desc.to_string(index=False))
    sec(f"1. Valores marcados (|z robusto| > {a.z_outlier})")
    print(outl.to_string(index=False) if len(outl) else "ninguno")
    if rango is not None:
        sec("1. Rango");  print(rango.to_string(index=False))
    sec("2. Varianzas (descriptivo)");  print(var_tab.to_string(index=False))
    print(f"Brown-Forsythe global p={var_glob['BF_global_p']:.4g} | cociente máx/mín = "
          f"{var_glob['cociente_max_min']:.3g}")
    sec("3. Normalidad (usar p_calibrado)");  print(norm_tab.to_string(index=False))
    sec(f"4-5. PRINCIPAL: {nombre}")
    print(comp.drop(columns=["ajuste"]).to_string(index=False))
    if conc is not None:
        sec("5b. Concordancia entre métodos (sensibilidad)");  print(conc.to_string(index=False))
    sec("6. Ómnibus (informativo)");  print(omni.to_string(index=False))
    sec("7. Sensibilidad sin valores marcados")
    print(sens.to_string(index=False) if sens is not None else "no aplica (nada marcado)")
    if bl is not None:
        sec("8. Bloques");  print(bl[0].to_string());  print(bl[1].to_string(index=False))
        print(bl[2])
        if bl[4] is not None:
            print(bl[4][["tratamiento", "n_trat", "p_ajustado", "clasificacion"]]
                  .to_string(index=False))
    if avisos:
        sec("ADVERTENCIAS")
        for t in avisos:
            print(" - " + t)

    # ---- Archivos
    meta = {"version_script": VERSION, "fecha": datetime.datetime.now().isoformat(timespec="seconds"),
            "archivo": str(path), "sha256": sha256(path), "control": control,
            "metodo_principal": nombre, "eleccion": razon, "alpha": a.alpha,
            "delta": a.delta, "direccion": a.direccion, "ajuste": a.ajuste,
            "z_outlier": a.z_outlier, "semilla": a.semilla, "n_sim": a.n_sim,
            "python": platform.python_version(), "numpy": np.__version__,
            "scipy": scipy.__version__, "pandas": pd.__version__}
    xlsx_out = outdir / f"{stem}_resultados.xlsx"
    with pd.ExcelWriter(xlsx_out) as w:
        pd.DataFrame(LEEME, columns=["hoja", "contenido", "como_leer"]).to_excel(
            w, sheet_name="LEEME", index=False)
        pd.DataFrame({"campo": list(meta), "valor": [str(v) for v in meta.values()]}
                     ).to_excel(w, sheet_name="metodo", index=False)
        comp.to_excel(w, sheet_name="comparaciones", index=False)
        if conc is not None:
            conc.to_excel(w, sheet_name="concordancia", index=False)
        if sens is not None:
            sens.to_excel(w, sheet_name="sensib_outliers", index=False)
        if bl is not None:
            bl[0].to_excel(w, sheet_name="bloque_tabla")
            bl[1].to_excel(w, sheet_name="bloque_resumen", index=False)
            pd.DataFrame([bl[2]]).to_excel(w, sheet_name="bloque_global", index=False)
            if bl[4] is not None:
                bl[4].to_excel(w, sheet_name="comparaciones_medias_bloque", index=False)
        omni.to_excel(w, sheet_name="omnibus", index=False)
        var_tab.to_excel(w, sheet_name="varianzas", index=False)
        pd.DataFrame([var_glob]).to_excel(w, sheet_name="varianzas_global", index=False)
        pd.DataFrame([mv]).to_excel(w, sheet_name="relacion_media_var", index=False)
        norm_tab.to_excel(w, sheet_name="normalidad", index=False)
        outl.to_excel(w, sheet_name="outliers", index=False)
        if rango is not None:
            rango.to_excel(w, sheet_name="rango", index=False)
        prec.to_excel(w, sheet_name="precision", index=False)
        desc.to_excel(w, sheet_name="descriptivos", index=False)
        pd.DataFrame({"advertencia": avisos}).to_excel(w, sheet_name="advertencias", index=False)

    graf_datos(grupos, mascaras, bloques, outdir / f"{stem}_datos_crudos.png")
    graf_qq(qq, norm_glob["p_calibrado"], outdir / f"{stem}_qq_calibrado.png")
    graf_residuos(grupos, outdir / f"{stem}_residuos.png")
    graf_estimaciones(comp, cfg, f"Principal: {nombre}", outdir / f"{stem}_estimaciones.png")
    graf_precision(prec, cfg, outdir / f"{stem}_precision.png")
    if bl is not None:
        graf_bloques(bl[3], control, outdir / f"{stem}_bloques.png")
    escribir_interpretacion(outdir / f"{stem}_interpretacion.txt", comp, cfg, nombre,
                            control, avisos, extras)
    print(f"\nResultados: {xlsx_out}\nInterpretación: {stem}_interpretacion.txt\n"
          f"Gráficos: {stem}_*.png (en {outdir})")


if __name__ == "__main__":
    main()
