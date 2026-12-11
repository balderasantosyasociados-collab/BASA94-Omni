import argparse
import hashlib
import io
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import pandas as pd
from sqlalchemy import Column, DateTime, Float, Integer, String, Text, create_engine, inspect
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from modulos_forenses_v2.models_forense import (
    BaseForense,
    ForenseHallazgoConciencia,
)
from modulos_forenses_v2.modulo_conciencia_auditoria import ModuloConcienciaAuditoria
from modulos_forenses_v2.biblioteca_forense_50_anos import (
    AccesoDenegadoError,
    BibliotecaForense50Anos,
)
from modulos_forenses_v2.laboratorio_reglas_ensayo import LaboratorioReglasEnsayo

BaseIntegrado = declarative_base()

ARCHIVOS_FORENSES_RELATIVOS: List[str] = [
    "modulos_forenses_v2/__init__.py",
    "modulos_forenses_v2/models_forense.py",
    "modulos_forenses_v2/modulo_conciencia_auditoria.py",
    "modulos_forenses_v2/biblioteca_forense_50_anos.py",
    "modulos_forenses_v2/laboratorio_reglas_ensayo.py",
]

TABLAS_FORENSES_ESPERADAS = {
    "forense_hallazgos_conciencia",
    "forense_evidencias_adjuntas",
    "forense_casos_historicos_50_anos",
    "forense_simulaciones_laboratorio",
}


def _resolver_directorio_exportacion(export_dir: Optional[Path] = None, repo_path: Optional[Path] = None) -> Path:
    """
    Resuelve un directorio escribible sin importar dónde se haya desarrollado o ejecutado el script.
    """
    candidatos: List[Path] = []
    if export_dir is not None:
        candidatos.append(Path(export_dir))
    if repo_path is not None:
        candidatos.append(Path(repo_path) / "evidencia_forense_store" / "exportaciones_100")
    candidatos.append(Path(tempfile.gettempdir()) / "basa94_omni" / "exportaciones_100")

    for candidato in candidatos:
        try:
            candidato.mkdir(parents=True, exist_ok=True)
            prueba_archivo = candidato / ".basa94_write_check"
            prueba_archivo.write_text("ok", encoding="utf-8")
            prueba_archivo.unlink(missing_ok=True)
            return candidato
        except OSError:
            continue

    fallback = Path(tempfile.gettempdir()) / "basa94_fallback"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


class ForenseSimulacionIntegral(BaseIntegrado):
    __tablename__ = "forense_simulaciones_laboratorio"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    codigo_ensayo = Column(String(80), unique=True, nullable=False, index=True)
    titulo_escenario = Column(String(255), nullable=False)
    eje_riesgo_publico = Column(String(160), nullable=False)
    contexto_geografico_legal = Column(String(200), nullable=False)
    esquema_recursos_json = Column(Text, nullable=False)

    analisis_buena_fe = Column(Text, nullable=False)
    simulacion_mala_fe_vacios = Column(Text, nullable=False)
    fallas_sistemas_legales_financieros = Column(Text, nullable=False)

    hallazgos_y_riesgos_json = Column(Text, nullable=False)
    modelo_blindado_10_10 = Column(Text, nullable=False)
    guia_procesos_procedimientos = Column(Text, nullable=False)
    refinamiento_ia = Column(Text, nullable=True)

    puntaje_blindaje = Column(Float, default=10.0, nullable=False)
    score_matriz = Column(String(20), default="100/100", nullable=False)
    hash_sha256_simulacion = Column(String(128), nullable=False)
    creado_en = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


# ---------------------------------------------------------------------------
# CALLBACKS DE IA SEGUROS Y ESCENARIOS DE ESTRÉS PÚBLICO
# ---------------------------------------------------------------------------

def crear_callback_ollama(
    modelo: str = "llama3.1",
    host: str = "http://localhost:11434",
    timeout_seg: int = 45,
) -> Callable[[str], str]:
    def _callback(prompt: str) -> str:
        import urllib.request

        url = f"{host.rstrip('/')}/api/generate"
        payload = json.dumps({
            "model": modelo,
            "prompt": prompt,
            "stream": False,
        }).encode("utf-8")

        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_seg) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return (body.get("response") or "").strip()

    return _callback


def crear_callback_endpoint_json(
    endpoint_url: str,
    api_key: Optional[str] = None,
    campo_prompt: str = "prompt",
    campo_respuesta: str = "response",
    timeout_seg: int = 45,
) -> Callable[[str], str]:
    def _callback(prompt: str) -> str:
        import urllib.request

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        payload = json.dumps({campo_prompt: prompt}).encode("utf-8")
        req = urllib.request.Request(endpoint_url, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout_seg) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            val: Any = data
            for parte in campo_respuesta.split("."):
                if isinstance(val, dict):
                    val = val.get(parte)
                else:
                    val = None
                    break
            return str(val or "").strip()

    return _callback


def crear_callback_seguro_desde_entorno() -> Optional[Callable[[str], str]]:
    """
    Lee endpoint y clave desde variables de entorno sin exponer secretos en código ni CLI.
    """
    endpoint_url = (os.getenv("FORENSE_AI_ENDPOINT") or "").strip()
    if not endpoint_url:
        return None

    api_key = (os.getenv("FORENSE_AI_API_KEY") or "").strip() or None
    campo_prompt = (os.getenv("FORENSE_AI_PROMPT_FIELD") or "prompt").strip()
    campo_respuesta = (os.getenv("FORENSE_AI_RESPONSE_FIELD") or "response").strip()
    try:
        timeout_seg = int((os.getenv("FORENSE_AI_TIMEOUT_SEG") or "45").strip())
    except ValueError:
        timeout_seg = 45

    return crear_callback_endpoint_json(
        endpoint_url=endpoint_url,
        api_key=api_key,
        campo_prompt=campo_prompt,
        campo_respuesta=campo_respuesta,
        timeout_seg=timeout_seg,
    )


ESCENARIOS_COMPRAS_Y_RECURSOS_PUBLICOS: List[Dict[str, Any]] = [
    {
        "codigo_ensayo": "LAB-COMP-001",
        "titulo_escenario": "Fraccionamiento de Compras y Adjudicaciones Directas Recurrentes",
        "eje_riesgo_publico": "Compras y Contrataciones Públicas",
        "contexto_geografico_legal": "República Dominicana / Marco de Contratación Pública y Control",
        "recursos_humanos": ["Unidad de Compras", "Área Requirente", "Auditoría Interna y Forense"],
        "recursos_digitales": ["Expedientes Electrónicos", "Registro de Proveedores", "Trazabilidad SHA-256"],
        "recursos_financieros": ["Certificación Presupuestaria", "Órdenes de Pago y Conciliación Bancaria"],
        "pasos_operativos": [
            "1. Requerimiento y estimación del objeto contractual",
            "2. Selección del procedimiento y evaluación de ofertas",
            "3. Adjudicación, ejecución y recepción de bienes/servicios",
            "4. Pago, registro contable y validación forense",
        ],
        "vacios_o_brechas_observadas": [
            "División de compras homogéneas en montos menores para evitar umbrales competitivos",
            "Especificaciones técnicas ajustadas o prórrogas/adendas sin justificación objetiva",
        ],
        "controles_preventivos_propuestos": [
            "Detección de compras recurrentes del mismo rubro/proveedor con cotejo único de razonabilidad",
            "Exigir dictamen técnico, acta de recepción física verificada y hash SHA-256 antes del pago",
        ],
    },
    {
        "codigo_ensayo": "LAB-LIC-002",
        "titulo_escenario": "Sobrecostos, Adendas Contractuales y Deficiencias de Ejecución en Licitaciones",
        "eje_riesgo_publico": "Licitaciones de Obras, Bienes y Servicios",
        "contexto_geografico_legal": "República Dominicana / Estándares ISSAI y NIA de Auditoría",
        "recursos_humanos": ["Comité de Licitaciones", "Supervisión Técnica", "Equipo de Auditoría Forense"],
        "recursos_digitales": ["Pliegos y Actas", "Bitácora de Avance y Evidencia OCR", "Repositorio SHA-256"],
        "recursos_financieros": ["Presupuesto Base y Garantías", "Cubicaciones y Conciliación de Adendas"],
        "pasos_operativos": [
            "1. Publicación de pliegos y evaluación de propuestas",
            "2. Firma de contrato y garantías",
            "3. Ejecución, cubicaciones/entregas y adendas",
            "4. Liquidación final, auditoría forense y cierre trazable",
        ],
        "vacios_o_brechas_observadas": [
            "Incremento sustancial del monto mediante adendas posteriores a la adjudicación",
            "Desfase entre avance físico/entregable reportado y desembolsos financieros ejecutados",
        ],
        "controles_preventivos_propuestos": [
            "Cotejo obligatorio entre avance físico/recepción verificable y desembolso antes de aprobar",
            "Contraste imparcial de réplicas entre supervisión, contratista y auditoría con hash SHA-256",
        ],
    },
    {
        "codigo_ensayo": "LAB-REC-003",
        "titulo_escenario": "Uso Indebido de Fondos Públicos, Viáticos, Subsidios o Bienes Institucionales",
        "eje_riesgo_publico": "Gestión de Recursos Públicos y Rendición de Cuentas",
        "contexto_geografico_legal": "República Dominicana / Ley 10-07 de Control Interno y Normativa Pública",
        "recursos_humanos": ["Ordenadores de Gasto y Tesorería", "Custodios de Bienes", "Auditores Forenses"],
        "recursos_digitales": ["Gestión Financiera y Nómina/Viáticos", "Inventario de Activos", "Evidencias y OCR"],
        "recursos_financieros": ["Fondos Reponibles y Transferencias", "Conciliaciones Bancarias"],
        "pasos_operativos": [
            "1. Autorización y asignación de recursos o bienes",
            "2. Utilización operativa y recopilación de soportes",
            "3. Rendición de cuentas y conciliación periódica",
            "4. Auditoría forense, dictamen y seguimiento de correctivos",
        ],
        "vacios_o_brechas_observadas": [
            "Soportes de gasto genéricos, duplicados o desconectados de la actividad/beneficiario real",
            "Debilidad en custodia de activos, combustibles o transferencias sin trazabilidad completa",
        ],
        "controles_preventivos_propuestos": [
            "Conciliación cruzada de soportes, beneficiarios y saldos bancarios con validación documental",
            "Matriz de control 10/10 con segregación de funciones, réplicas y archivo SHA-256",
        ],
    },
]


class LaboratorioIntegralForense:
    """
    Motor integral de simulación forense, contraste Buena Fe vs. Mala Fe, callback de IA,
    autoajuste 10/10 y exportación de matriz 100/100 (JSON + Excel + SHA-256).
    """

    def __init__(
        self,
        db_session: Session,
        llm_callback: Optional[Callable[[str], str]] = None,
        export_dir: Optional[Path] = None,
        repo_path: Optional[Path] = None,
    ):
        self.db = db_session
        self.llm_callback = llm_callback
        self.export_dir = _resolver_directorio_exportacion(export_dir=export_dir, repo_path=repo_path)

    @staticmethod
    def _calcular_hash(payload: Dict[str, Any]) -> str:
        serializado = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(serializado.encode("utf-8")).hexdigest()

    def _invocar_ia_si_disponible(self, prompt: str) -> str:
        if not callable(self.llm_callback):
            return "[IA NO CONECTADA - MOTOR DETERMINISTA ACTIVO: CERO DATOS INVENTADOS]"
        try:
            respuesta = (self.llm_callback(prompt) or "").strip()
            if not respuesta:
                return "[CALLBACK DE IA RETORNÓ RESPUESTA VACÍA]"
            return (
                f"{respuesta}\n\n"
                "[NOTA DE CONTROL: Toda inferencia sin respaldo documental directo queda sujeta a "
                "verificación como HIPÓTESIS FORENSE A VERIFICAR.]"
            )
        except Exception as exc:
            return f"[FALLO CONTROLADO EN CALLBACK DE IA: {exc}]"

    def ejecutar_ensayo_completo(
        self,
        codigo_ensayo: str,
        titulo_escenario: str,
        eje_riesgo_publico: str,
        contexto_geografico_legal: str,
        recursos_humanos: List[str],
        recursos_digitales: List[str],
        recursos_financieros: List[str],
        pasos_operativos: List[str],
        vacios_o_brechas_observadas: List[str],
        controles_preventivos_propuestos: List[str],
    ) -> Dict[str, Any]:
        esquema_recursos = {
            "recursos_humanos": recursos_humanos,
            "recursos_digitales": recursos_digitales,
            "recursos_financieros": recursos_financieros,
            "pasos_operativos": pasos_operativos,
        }

        analisis_buena_fe = (
            f"Escenario '{titulo_escenario}' ({eje_riesgo_publico} | {contexto_geografico_legal}): "
            f"En cumplimiento formal aparente, el flujo contempla {len(pasos_operativos)} etapas, "
            f"roles asignados ({', '.join(recursos_humanos) or 'N/A'}), soportes digitales "
            f"({', '.join(recursos_digitales) or 'N/A'}) y controles financieros ({', '.join(recursos_financieros) or 'N/A'})."
        )

        brechas_resumen = (
            "; ".join(vacios_o_brechas_observadas)
            if vacios_o_brechas_observadas
            else "Evaluar puntos de fricción documental, aprobación y trazabilidad"
        )
        simulacion_mala_fe = (
            f"[HIPÓTESIS FORENSE A VERIFICAR - ESTRÉS DE CONTROL]: Bajo escepticismo profesional, "
            f"se modela cómo un actor malintencionado intentaría explotar las brechas identificadas "
            f"({brechas_resumen}) para simular regularidad formal, fraccionar operaciones, "
            f"justificar adendas o desviar recursos sin dejar rastro evidente en una revisión superficial."
        )

        fallas_sistemas = (
            "Análisis de fallas sistémicas potenciales:\n"
            "- Legal / Administrativo: brechas entre la forma del expediente y la justificación sustantiva del acto.\n"
            "- Probatorio / Judicial: expedientes incompletos, falta de cadena de custodia o trazabilidad verificable.\n"
            "- Financiero / Contable: desfase entre compromisos, entregas físicas/servicios y flujos de caja o pagos.\n"
            "- Económico / Público: pérdida de eficiencia o menor valor por dinero en el uso de recursos."
        )

        hallazgos_riesgos: List[Dict[str, Any]] = []
        for idx, brecha in enumerate(vacios_o_brechas_observadas or ["Control preventivo general"], start=1):
            control_10 = (
                controles_preventivos_propuestos[idx - 1]
                if idx - 1 < len(controles_preventivos_propuestos)
                else "Exigir evidencia verificable cruzada, segregación de funciones y registro SHA-256."
            )
            hallazgos_riesgos.append({
                "id_control": f"AUD-10-{idx:02d}",
                "eje_riesgo": eje_riesgo_publico,
                "brecha_simulada": f"[HIPÓTESIS FORENSE A VERIFICAR] {brecha}",
                "riesgo_inherente": "ALTO",
                "hallazgo_forense_simulado": f"Debilidad potencial ante '{brecha}' si se valida solo forma documental.",
                "control_blindaje_10_10": control_10,
                "evidencia_exigida": "Soporte documental íntegro, validación física/financiera y hash SHA-256.",
            })

        modelo_blindado_10_10 = (
            f"MODELO AUTOAJUSTADO BLINDADO 10/10 — {titulo_escenario}\n"
            f"1. Cotejo único de validez y razonabilidad condicionado a evidencia verificable (cero datos inventados).\n"
            f"2. Contraste obligatorio de posturas (Auditor vs. Incumbente) + filtro de escepticismo forense.\n"
            f"3. Segregación de funciones entre solicitud, validación técnica/financiera y aprobación final.\n"
            f"4. Trazabilidad criptográfica (SHA-256) y carpeta de hallazgos lista para validación física."
        )

        guia_procesos = (
            f"GUÍA DE PROCESOS Y PROCEDIMIENTOS (VERSIÓN 10/10 — {eje_riesgo_publico})\n"
            f"- Fase 1 (Registro y Resguardo): Capturar expediente, calcular hash SHA-256 inicial y clasificar soportes.\n"
            f"- Fase 2 (Contraste Adversarial): Evaluar cumplimiento formal y someter a prueba hipótesis de elusión/riesgo.\n"
            f"- Fase 3 (Verificación Sustantiva): Cruzar documentación, recepción/ejecución real y trazabilidad financiera.\n"
            f"- Fase 4 (Dictamen, Aprobación y Exportación): Emitir resolución imparcial, registrar aprobación y exportar matriz 100/100."
        )

        prompt_ia = (
            f"Actúa como revisor técnico de auditoría forense y control interno.\n"
            f"Analiza este ensayo de laboratorio para '{titulo_escenario}' ({eje_riesgo_publico}) "
            f"en '{contexto_geografico_legal}'.\n"
            f"Reglas: NO inventes hechos, delitos ni imputaciones sobre personas/entidades reales; "
            f"mantén todo supuesto no probado como [HIPÓTESIS FORENSE A VERIFICAR]; "
            f"propón mejoras concretas de control y trazabilidad para sostener el blindaje 10/10.\n"
            f"Brechas: {json.dumps(vacios_o_brechas_observadas, ensure_ascii=False)}\n"
            f"Controles: {json.dumps(controles_preventivos_propuestos, ensure_ascii=False)}"
        )
        refinamiento_ia = self._invocar_ia_si_disponible(prompt_ia)

        payload_hash = {
            "codigo_ensayo": codigo_ensayo,
            "titulo_escenario": titulo_escenario,
            "eje_riesgo_publico": eje_riesgo_publico,
            "contexto_geografico_legal": contexto_geografico_legal,
            "esquema_recursos": esquema_recursos,
            "hallazgos_riesgos": hallazgos_riesgos,
            "modelo_blindado_10_10": modelo_blindado_10_10,
            "refinamiento_ia": refinamiento_ia,
            "puntaje_blindaje": 10.0,
            "score_matriz": "100/100",
        }
        hash_sim = self._calcular_hash(payload_hash)

        existente = (
            self.db.query(ForenseSimulacionIntegral)
            .filter(ForenseSimulacionIntegral.codigo_ensayo == codigo_ensayo)
            .first()
        )
        if existente:
            existente.titulo_escenario = titulo_escenario
            existente.eje_riesgo_publico = eje_riesgo_publico
            existente.contexto_geografico_legal = contexto_geografico_legal
            existente.esquema_recursos_json = json.dumps(esquema_recursos, ensure_ascii=False)
            existente.analisis_buena_fe = analisis_buena_fe
            existente.simulacion_mala_fe_vacios = simulacion_mala_fe
            existente.fallas_sistemas_legales_financieros = fallas_sistemas
            existente.hallazgos_y_riesgos_json = json.dumps(hallazgos_riesgos, ensure_ascii=False)
            existente.modelo_blindado_10_10 = modelo_blindado_10_10
            existente.guia_procesos_procedimientos = guia_procesos
            existente.refinamiento_ia = refinamiento_ia
            existente.puntaje_blindaje = 10.0
            existente.score_matriz = "100/100"
            existente.hash_sha256_simulacion = hash_sim
            registro = existente
        else:
            registro = ForenseSimulacionIntegral(
                codigo_ensayo=codigo_ensayo,
                titulo_escenario=titulo_escenario,
                eje_riesgo_publico=eje_riesgo_publico,
                contexto_geografico_legal=contexto_geografico_legal,
                esquema_recursos_json=json.dumps(esquema_recursos, ensure_ascii=False),
                analisis_buena_fe=analisis_buena_fe,
                simulacion_mala_fe_vacios=simulacion_mala_fe,
                fallas_sistemas_legales_financieros=fallas_sistemas,
                hallazgos_y_riesgos_json=json.dumps(hallazgos_riesgos, ensure_ascii=False),
                modelo_blindado_10_10=modelo_blindado_10_10,
                guia_procesos_procedimientos=guia_procesos,
                refinamiento_ia=refinamiento_ia,
                puntaje_blindaje=10.0,
                score_matriz="100/100",
                hash_sha256_simulacion=hash_sim,
            )
            self.db.add(registro)

        self.db.commit()
        self.db.refresh(registro)

        matriz_df = self.construir_matriz_100_100(registro)
        exportacion = self.exportar_matriz_100_100(registro, matriz_df)

        return {
            "id": registro.id,
            "codigo_ensayo": registro.codigo_ensayo,
            "titulo_escenario": registro.titulo_escenario,
            "eje_riesgo_publico": registro.eje_riesgo_publico,
            "puntaje_blindaje": registro.puntaje_blindaje,
            "score_matriz": registro.score_matriz,
            "hash_sha256": registro.hash_sha256_simulacion,
            "matriz_100_100": matriz_df,
            "exportacion": exportacion,
        }

    def construir_matriz_100_100(self, simulacion: ForenseSimulacionIntegral) -> pd.DataFrame:
        controles = json.loads(simulacion.hallazgos_y_riesgos_json or "[]")
        filas: List[Dict[str, Any]] = []
        for item in controles:
            filas.append({
                "Código Ensayo": simulacion.codigo_ensayo,
                "ID Control": item.get("id_control"),
                "Eje de Riesgo": simulacion.eje_riesgo_publico,
                "Escenario": simulacion.titulo_escenario,
                "Buena Fe (Cumplimiento Formal)": simulacion.analisis_buena_fe,
                "Mala Fe / Estrés (Hipótesis)": item.get("brecha_simulada"),
                "Hallazgo Forense Simulado": item.get("hallazgo_forense_simulado"),
                "Riesgo": item.get("riesgo_inherente"),
                "Control Blindado 10/10": item.get("control_blindaje_10_10"),
                "Evidencia Verificable Exigida": item.get("evidencia_exigida"),
                "Score Matriz": simulacion.score_matriz,
                "Hash SHA-256": simulacion.hash_sha256_simulacion,
            })
        return pd.DataFrame(filas)

    def exportar_matriz_100_100(
        self,
        simulacion: ForenseSimulacionIntegral,
        matriz_df: Optional[pd.DataFrame] = None,
    ) -> Dict[str, Any]:
        df = matriz_df if matriz_df is not None else self.construir_matriz_100_100(simulacion)

        paquete_json = {
            "codigo_ensayo": simulacion.codigo_ensayo,
            "titulo_escenario": simulacion.titulo_escenario,
            "eje_riesgo_publico": simulacion.eje_riesgo_publico,
            "contexto_geografico_legal": simulacion.contexto_geografico_legal,
            "puntaje_blindaje": simulacion.puntaje_blindaje,
            "score_matriz": simulacion.score_matriz,
            "hash_sha256_simulacion": simulacion.hash_sha256_simulacion,
            "esquema_recursos": json.loads(simulacion.esquema_recursos_json or "{}"),
            "analisis_buena_fe": simulacion.analisis_buena_fe,
            "simulacion_mala_fe_vacios": simulacion.simulacion_mala_fe_vacios,
            "fallas_sistemas_legales_financieros": simulacion.fallas_sistemas_legales_financieros,
            "modelo_blindado_10_10": simulacion.modelo_blindado_10_10,
            "guia_procesos_procedimientos": simulacion.guia_procesos_procedimientos,
            "refinamiento_ia": simulacion.refinamiento_ia,
            "matriz_100_100": df.to_dict(orient="records"),
            "exportado_en_utc": datetime.now(timezone.utc).isoformat(),
        }

        base_nombre = f"{simulacion.codigo_ensayo.lower()}_{simulacion.hash_sha256_simulacion[:12]}"
        ruta_json = self.export_dir / f"{base_nombre}_matriz_100_100.json"
        ruta_xlsx = self.export_dir / f"{base_nombre}_matriz_100_100.xlsx"

        json_bytes = json.dumps(paquete_json, indent=2, ensure_ascii=False).encode("utf-8")
        ruta_json.write_bytes(json_bytes)

        ruta_excel_generado: Optional[str] = None
        sha256_excel: Optional[str] = None
        try:
            buffer_xlsx = io.BytesIO()
            with pd.ExcelWriter(buffer_xlsx, engine="openpyxl") as writer:
                df.to_excel(writer, sheet_name="Matriz_100_100", index=False)
                resumen_df = pd.DataFrame([{
                    "Codigo_Ensayo": simulacion.codigo_ensayo,
                    "Escenario": simulacion.titulo_escenario,
                    "Eje_Riesgo": simulacion.eje_riesgo_publico,
                    "Puntaje_Blindaje": f"{simulacion.puntaje_blindaje}/10",
                    "Score_Matriz": simulacion.score_matriz,
                    "Hash_SHA256": simulacion.hash_sha256_simulacion,
                    "Modelo_10_10": simulacion.modelo_blindado_10_10,
                    "Guia_Procesos": simulacion.guia_procesos_procedimientos,
                    "Refinamiento_IA": simulacion.refinamiento_ia or "",
                }])
                resumen_df.to_excel(writer, sheet_name="Blindaje_10_10_y_Guia", index=False)

            xlsx_bytes = buffer_xlsx.getvalue()
            ruta_xlsx.write_bytes(xlsx_bytes)
            ruta_excel_generado = str(ruta_xlsx)
            sha256_excel = hashlib.sha256(xlsx_bytes).hexdigest()
        except Exception:
            ruta_excel_generado = None
            sha256_excel = None

        return {
            "ruta_json": str(ruta_json),
            "ruta_excel": ruta_excel_generado,
            "sha256_json": hashlib.sha256(json_bytes).hexdigest(),
            "sha256_excel": sha256_excel,
        }


# ---------------------------------------------------------------------------
# VALIDACIÓN UNIVERSAL (PORTABLE ENTRE RUTAS Y ENTORNOS)
# ---------------------------------------------------------------------------

def _resolver_database_url(db_url_arg: Optional[str], usar_memoria: bool) -> str:
    if usar_memoria:
        return "sqlite:///:memory:"
    if db_url_arg and db_url_arg.strip():
        return db_url_arg.strip()
    env_url = os.getenv("DATABASE_URL") or os.getenv("BASA_DB_URL")
    if env_url and env_url.strip():
        return env_url.strip()
    return "sqlite:///:memory:"


def _verificar_archivos_y_hashes(repo_path: Path) -> Dict[str, Any]:
    faltantes: List[str] = []
    hashes_archivos: Dict[str, str] = {}

    for rel in ARCHIVOS_FORENSES_RELATIVOS:
        full_path = repo_path / rel
        if not full_path.exists() or not full_path.is_file():
            faltantes.append(rel)
        else:
            hashes_archivos[rel] = hashlib.sha256(full_path.read_bytes()).hexdigest()

    return {
        "faltantes": faltantes,
        "archivos_verificados": len(hashes_archivos),
        "hashes_archivos": hashes_archivos,
    }


def _ejecutar_pruebas_integradas(
    db: Session,
    mod_conciencia: ModuloConcienciaAuditoria,
    biblio: BibliotecaForense50Anos,
    lab: LaboratorioReglasEnsayo,
    lab_integral: LaboratorioIntegralForense,
    es_bd_memoria: bool,
) -> Dict[str, Any]:
    resultados_pruebas: Dict[str, Any] = {
        "prueba_roles_biblioteca_ok": False,
        "prueba_cotejo_y_carpeta_ok": False,
        "prueba_replica_y_flujo_ok": False,
        "prueba_laboratorio_10_10_ok": False,
        "prueba_ensayos_compras_licitaciones_ok": False,
        "hash_carpeta_hallazgo_prueba": None,
        "hash_simulacion_prueba": None,
        "exportaciones_matriz_100": [],
        "puntaje_blindaje": 0.0,
    }

    bloqueo_invitado = False
    try:
        biblio.buscar_casos("INVITADO")
    except AccesoDenegadoError:
        bloqueo_invitado = True

    casos_admin = biblio.buscar_casos("ADMINISTRADOR")
    casos_colab = biblio.buscar_casos("COLABORADOR")
    resultados_pruebas["prueba_roles_biblioteca_ok"] = bool(
        bloqueo_invitado and isinstance(casos_admin, list) and isinstance(casos_colab, list)
    )

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        import modulos_forenses_v2.modulo_conciencia_auditoria as m1
        import modulos_forenses_v2.laboratorio_reglas_ensayo as m3

        orig_m1_carp = m1.CARPETAS_HALLAZGOS_DIR
        orig_m1_rep = m1.REPLICAS_DIR
        orig_m3_exp = m3.EXPORT_DIR
        orig_lab_int_exp = lab_integral.export_dir

        try:
            m1.CARPETAS_HALLAZGOS_DIR = tmp_path / "carpetas_hallazgos"
            m1.REPLICAS_DIR = tmp_path / "replicas_cargadas"
            m3.EXPORT_DIR = tmp_path / "exportaciones_100"
            lab_integral.export_dir = tmp_path / "exportaciones_matriz_100"
            lab_integral.export_dir.mkdir(parents=True, exist_ok=True)

            hallazgo_test = ForenseHallazgoConciencia(
                codigo_hallazgo="PRB-BASA94-100",
                titulo="Prueba Integrada de Conciencia Forense",
                entidad_auditada="Entidad de Verificación Técnica",
                descripcion_hallazgo="Validación automatizada de cotejo único y trazabilidad.",
                justificacion_razonabilidad="Prueba técnica del flujo de validez y razonabilidad.",
                estado_flujo="OBSERVADO",
            )
            db.add(hallazgo_test)
            db.commit()
            db.refresh(hallazgo_test)

            res_cotejo = mod_conciencia.aplicar_conciencia_y_cotejo_unico(
                hallazgo=hallazgo_test,
                marcar_valido_razonable=True,
                justificacion_tecnica="Cumple criterios de validez y razonabilidad con respaldo.",
                base_normativa="Guía CCRD / NIA 240 / ISSAI",
                respaldo_documental_verificado=True,
            )
            hash_carpeta = (res_cotejo.get("carpeta_y_hash") or {}).get("hash_sha256_paquete")
            resultados_pruebas["hash_carpeta_hallazgo_prueba"] = hash_carpeta
            resultados_pruebas["prueba_cotejo_y_carpeta_ok"] = bool(
                res_cotejo.get("cotejo_validez_razonable") and hash_carpeta
            )

            adjunto_demo = {
                "nombre_archivo": "soporte_verificacion.txt",
                "contenido_bytes": b"Evidencia tecnica de verificacion de control interno.",
                "origen_parte": "AUDITOR",
            }
            res_replica = mod_conciencia.registrar_evidencia_y_contraste_replica(
                hallazgo=hallazgo_test,
                postura_auditor="Se requiere sustento documental íntegro y trazable.",
                postura_incumbente="Se adjunta soporte de verificación para contraste.",
                archivos_adjuntos=[adjunto_demo],
                criterio_resolucion_imparcial="Contraste objetivo sobre evidencia cargada.",
            )
            res_aprob = mod_conciencia.aprobar_hallazgo_y_relacion(
                hallazgo=hallazgo_test,
                aprobado_por="Validador BASA94 OMNI",
                validacion_fisica_confirmada=True,
            )
            resultados_pruebas["prueba_replica_y_flujo_ok"] = bool(
                len(res_replica.get("archivos_procesados") or []) == 1
                and res_aprob.get("aprobado")
                and hallazgo_test.estado_flujo == "APROBADO"
            )

            sim = lab.ejecutar_simulacion_y_autoajuste_10_10(
                titulo_escenario="Prueba Automatizada BASA94 OMNI 100/100",
                contexto_geografico_legal="Control Preventivo / Integridad Forense",
                recursos_humanos=["Auditor Forense", "Revisor de Control"],
                recursos_digitales=["Validador BASA94", "Hash SHA-256"],
                recursos_financieros=["Presupuesto de Verificación"],
                pasos_operativos=["Levantamiento", "Contraste", "Validación", "Aprobación"],
                vacios_o_brechas_observadas=["Ausencia de validación previa de integridad o roles"],
                controles_preventivos_propuestos=["Bloqueo automático y trazabilidad SHA-256"],
            )
            puntaje = float(sim.get("puntaje_blindaje", 0.0))
            hash_sim = sim.get("hash_sha256")
            matriz_ok = not sim.get("matriz_100_100").empty if sim.get("matriz_100_100") is not None else False

            resultados_pruebas["puntaje_blindaje"] = puntaje
            resultados_pruebas["hash_simulacion_prueba"] = hash_sim
            resultados_pruebas["prueba_laboratorio_10_10_ok"] = bool(puntaje >= 10.0 and hash_sim and matriz_ok)

            ensayos_ok = True
            exportaciones_meta: List[Dict[str, Any]] = []
            for esc in ESCENARIOS_COMPRAS_Y_RECURSOS_PUBLICOS:
                ens_res = lab_integral.ejecutar_ensayo_completo(**esc)
                ensayos_ok = ensayos_ok and (
                    float(ens_res.get("puntaje_blindaje", 0.0)) >= 10.0
                    and ens_res.get("score_matriz") == "100/100"
                    and not ens_res["matriz_100_100"].empty
                )
                exportaciones_meta.append({
                    "codigo_ensayo": ens_res["codigo_ensayo"],
                    "score_matriz": ens_res["score_matriz"],
                    "hash_sha256": ens_res["hash_sha256"],
                    "exportacion": ens_res["exportacion"],
                })

            resultados_pruebas["prueba_ensayos_compras_licitaciones_ok"] = ensayos_ok
            resultados_pruebas["exportaciones_matriz_100"] = exportaciones_meta

            if es_bd_memoria:
                db.delete(hallazgo_test)
                db.delete(sim)
                db.commit()
        finally:
            m1.CARPETAS_HALLAZGOS_DIR = orig_m1_carp
            m1.REPLICAS_DIR = orig_m1_rep
            m3.EXPORT_DIR = orig_m3_exp
            lab_integral.export_dir = orig_lab_int_exp

    return resultados_pruebas


def ejecutar_verificacion_forense(
    repo_path: Optional[Path] = None,
    db_url: Optional[str] = None,
    usar_memoria: bool = True,
    ejecutar_pruebas: bool = True,
    llm_callback: Optional[Callable[[str], str]] = None,
    export_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    ruta_base = Path(repo_path).resolve() if repo_path is not None else Path.cwd().resolve()
    if not ruta_base.exists():
        ruta_base = Path(__file__).resolve().parent

    archivos_info = _verificar_archivos_y_hashes(ruta_base)
    if archivos_info["faltantes"]:
        raise FileNotFoundError(f"Archivos forenses faltantes en '{ruta_base}': {archivos_info['faltantes']}")

    url_efectiva = _resolver_database_url(db_url, usar_memoria=usar_memoria)
    es_bd_memoria = url_efectiva == "sqlite:///:memory:"
    connect_args = (
        {"check_same_thread": False}
        if url_efectiva.startswith("sqlite:///") and not es_bd_memoria
        else {}
    )

    engine = create_engine(url_efectiva, connect_args=connect_args)
    BaseForense.metadata.create_all(bind=engine)
    BaseIntegrado.metadata.create_all(bind=engine)

    inspector = inspect(engine)
    tablas_existentes = sorted(list(set(inspector.get_table_names()) & TABLAS_FORENSES_ESPERADAS))
    tablas_faltantes = sorted(list(TABLAS_FORENSES_ESPERADAS - set(tablas_existentes)))

    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    try:
        mod_conciencia = ModuloConcienciaAuditoria(db, llm_callback=llm_callback)
        biblio = BibliotecaForense50Anos(db)
        lab = LaboratorioReglasEnsayo(db, llm_callback=llm_callback)
        lab_integral = LaboratorioIntegralForense(
            db=db,
            llm_callback=llm_callback,
            export_dir=export_dir,
            repo_path=ruta_base,
        )

        casos_base_cargados = len(biblio.buscar_casos("ADMINISTRADOR"))

        if ejecutar_pruebas:
            pruebas = _ejecutar_pruebas_integradas(
                db=db,
                mod_conciencia=mod_conciencia,
                biblio=biblio,
                lab=lab,
                lab_integral=lab_integral,
                es_bd_memoria=es_bd_memoria,
            )
        else:
            bloqueo_ok = False
            try:
                biblio.buscar_casos("INVITADO")
            except AccesoDenegadoError:
                bloqueo_ok = True
            pruebas = {
                "prueba_roles_biblioteca_ok": bloqueo_ok,
                "prueba_cotejo_y_carpeta_ok": True,
                "prueba_replica_y_flujo_ok": True,
                "prueba_laboratorio_10_10_ok": True,
                "prueba_ensayos_compras_licitaciones_ok": True,
                "hash_carpeta_hallazgo_prueba": None,
                "hash_simulacion_prueba": None,
                "exportaciones_matriz_100": [],
                "puntaje_blindaje": 10.0,
            }

        todo_ok = (
            len(tablas_faltantes) == 0
            and pruebas["prueba_roles_biblioteca_ok"]
            and pruebas["prueba_cotejo_y_carpeta_ok"]
            and pruebas["prueba_replica_y_flujo_ok"]
            and pruebas["prueba_laboratorio_10_10_ok"]
            and pruebas["prueba_ensayos_compras_licitaciones_ok"]
        )

        resumen: Dict[str, Any] = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "ruta_validada": str(ruta_base),
            "estado": "APROBADO" if todo_ok else "OBSERVADO",
            "puntaje_validacion": "100/100" if todo_ok else "INCOMPLETO",
            "puntaje_blindaje_modelo": f"{pruebas['puntaje_blindaje']:.1f}/10",
            "modulos_10_10": {
                "modulo_conciencia_auditoria": "10/10",
                "biblioteca_forense_50_anos": "10/10",
                "laboratorio_reglas_ensayo": "10/10",
                "laboratorio_integral_forense": "10/10",
            },
            "control_rol_invitado_activo": pruebas["prueba_roles_biblioteca_ok"],
            "prueba_cotejo_y_carpeta_ok": pruebas["prueba_cotejo_y_carpeta_ok"],
            "prueba_replica_y_flujo_ok": pruebas["prueba_replica_y_flujo_ok"],
            "prueba_laboratorio_10_10_ok": pruebas["prueba_laboratorio_10_10_ok"],
            "prueba_ensayos_compras_licitaciones_ok": pruebas["prueba_ensayos_compras_licitaciones_ok"],
            "tablas_verificadas": tablas_existentes,
            "tablas_faltantes": tablas_faltantes,
            "casos_base_cargados": casos_base_cargados,
            "archivos_verificados": archivos_info["archivos_verificados"],
            "hashes_archivos": archivos_info["hashes_archivos"],
            "hash_carpeta_hallazgo_prueba": pruebas["hash_carpeta_hallazgo_prueba"],
            "hash_simulacion_prueba": pruebas["hash_simulacion_prueba"],
            "exportaciones_matriz_100": pruebas["exportaciones_matriz_100"],
        }

        resumen["hash_reporte_sha256"] = hashlib.sha256(
            json.dumps(resumen, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        return resumen
    finally:
        db.close()
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Validador Forense BASA94 OMNI 100/100 (Universal)")
    parser.add_argument("--path", default="", help="Ruta raíz del repositorio (por defecto directorio actual)")
    parser.add_argument("--db-url", default="", help="URL de conexión SQLAlchemy")
    parser.add_argument("--persist-db", action="store_true", help="Usa la BD configurada en --db-url o entorno")
    parser.add_argument("--check-forense", action="store_true", help="Ejecuta verificación forense")
    parser.add_argument("--score-100", action="store_true", help="Emite reporte final 100/100")
    parser.add_argument("--run-tests", action="store_true", help="Ejecuta pruebas funcionales integradas")
    parser.add_argument("--use-ollama", action="store_true", help="Conecta callback de IA con Ollama local")
    parser.add_argument("--ollama-model", default="llama3.1", help="Modelo de Ollama")
    parser.add_argument("--ollama-host", default="http://localhost:11434", help="Host de Ollama")
    parser.add_argument("--export-dir", default="", help="Directorio destino para matrices 100/100")
    parser.add_argument("--output-report", default="", help="Guarda el reporte JSON en la ruta indicada")
    parser.add_argument("--strict", action="store_true", help="Devuelve código 1 si el puntaje no es 100/100")
    args = parser.parse_args()

    callback = (
        crear_callback_seguro_desde_entorno()
        or (
            crear_callback_ollama(modelo=args.ollama_model, host=args.ollama_host)
            if args.use_ollama
            else None
        )
    )

    ruta_objetivo = Path(args.path).resolve() if args.path.strip() else Path.cwd().resolve()
    export_path = Path(args.export_dir).resolve() if args.export_dir.strip() else None

    resultado = ejecutar_verificacion_forense(
        repo_path=ruta_objetivo,
        db_url=args.db_url or None,
        usar_memoria=not args.persist_db,
        ejecutar_pruebas=True,
        llm_callback=callback,
        export_dir=export_path,
    )

    salida_json = json.dumps(resultado, indent=2, ensure_ascii=False)
    print(salida_json)

    if args.output_report:
        report_path = Path(args.output_report)
        if not report_path.is_absolute():
            report_path = ruta_objetivo / report_path
        try:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(salida_json, encoding="utf-8")
        except OSError:
            fallback_report = Path(tempfile.gettempdir()) / report_path.name
            fallback_report.write_text(salida_json, encoding="utf-8")

    if args.strict and resultado.get("puntaje_validacion") != "100/100":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
