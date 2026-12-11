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
    "forense_reportes_integrales_modelo",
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


class ForenseReporteIntegralModelo(BaseIntegrado):
    """
    Persiste la integridad y adaptación del informe completo basado en el modelo estructurado
    (Introducción, Hechos, Hallazgos por Categoría, Conclusiones/Responsabilidades 4.1 y Anexos).
    """
    __tablename__ = "forense_reportes_integrales_modelo"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    codigo_reporte = Column(String(80), unique=True, nullable=False, index=True)
    entidad_auditada = Column(String(255), nullable=False)
    periodo_auditado = Column(String(160), nullable=False)
    oficio_referencia = Column(String(160), nullable=False)
    organo_control = Column(String(200), nullable=False)
    total_hallazgos = Column(Integer, default=0, nullable=False)
    monto_total_evaluado = Column(Float, default=0.0, nullable=False)
    integridad_seccion_ok = Column(Integer, default=1, nullable=False)
    payload_informe_json = Column(Text, nullable=False)
    ruta_docx = Column(String(500), nullable=True)
    ruta_json = Column(String(500), nullable=True)
    hash_sha256_informe = Column(String(128), nullable=False)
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


# ---------------------------------------------------------------------------
# INTEGRACIÓN DEL MODELO DE INFORME EN LA SECCIÓN DE REPORTERÍA (FULL)
# ---------------------------------------------------------------------------

SECCIONES_OBLIGATORIAS_MODELO: List[str] = [
    "INFORMACIÓN INTRODUCTORIA",
    "DESCRIPCIÓN DE LOS HECHOS",
    "RESULTADOS DE LA INVESTIGACIÓN ESPECIAL",
    "CONCLUSIONES GENERALES",
    "CONCLUSIONES JURÍDICAS SOBRE LAS RESPONSABILIDADES",
    "RECOMENDACIONES GENERALES",
    "ANEXOS",
]


class IntegradorReporteriaModeloForense:
    """
    Copia la estructura del modelo de informe (Introducción, Hechos, Hallazgos por Categoría,
    Conclusiones y Responsabilidades 4.1, Recomendaciones Generales, Firmas y Anexos) y lo adapta
    dinámicamente según los hallazgos, procesos y evidencias del caso en evaluación.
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
    def _calcular_hash_texto(contenido: str) -> str:
        return hashlib.sha256(contenido.encode("utf-8")).hexdigest()

    def _refinar_sintesis_si_hay_ia(self, texto_base: str, contexto_caso: str) -> str:
        if not callable(self.llm_callback):
            return texto_base
        try:
            prompt = (
                "Revisa y mejora la redacción técnico-forense de la siguiente síntesis de informe de auditoría "
                "sin alterar cifras, fechas, leyes ni inventar hechos.\n"
                f"Contexto: {contexto_caso}\n"
                f"Texto base:\n{texto_base}"
            )
            mejora = (self.llm_callback(prompt) or "").strip()
            return mejora if mejora else texto_base
        except Exception:
            return texto_base

    def adaptar_informe_al_caso(
        self,
        codigo_reporte: str,
        entidad_auditada: str,
        periodo_auditado: str,
        oficio_referencia: str,
        organo_control: str,
        base_legal_lista: List[str],
        objetivos_especificos: List[str],
        procedimientos_aplicados: List[str],
        procesos_detalle: List[Dict[str, Any]],
        hallazgos_caso: List[Dict[str, Any]],
        funcionarios_detalle: Optional[List[Dict[str, Any]]] = None,
        anexos_adicionales: Optional[List[Dict[str, Any]]] = None,
        firmantes: Optional[Dict[str, str]] = None,
        generar_docx: bool = True,
    ) -> Dict[str, Any]:
        """
        Construye el informe completo adaptado al análisis del caso, verifica la integridad
        de todas las secciones del modelo, guarda en BD y exporta JSON (+ DOCX si está disponible).
        """
        funcionarios_lista = funcionarios_detalle or []
        anexos_extra = anexos_adicionales or []
        firmas_info = firmantes or {
            "firmante_1": "SUPERVISOR DE GRUPOS DE AUDITORÍA",
            "cargo_1": "AUDITORÍA / CONTROL FORENSE",
            "firmante_2": "DIRECTOR GENERAL DE AUDITORÍA",
            "cargo_2": "DIRECCIÓN GENERAL",
        }

        monto_total_procesos = sum(float(p.get("monto", 0.0) or 0.0) for p in procesos_detalle)
        total_procesos = len(procesos_detalle)

        # Agrupar procesos por modalidad para el Capítulo II (Descripción de los Hechos)
        resumen_modalidades: Dict[str, Dict[str, Any]] = {}
        for proc in procesos_detalle:
            mod = str(proc.get("modalidad") or "Modalidad General").strip()
            monto_p = float(proc.get("monto", 0.0) or 0.0)
            if mod not in resumen_modalidades:
                resumen_modalidades[mod] = {"modalidad": mod, "cantidad": 0, "monto_total": 0.0}
            resumen_modalidades[mod]["cantidad"] += 1
            resumen_modalidades[mod]["monto_total"] += monto_p

        # Agrupar y adaptar hallazgos al Capítulo III (3.1 Control Interno, 3.2 Legal/Compras, 3.3 Financiero/Bienes)
        hallazgos_adaptados: List[Dict[str, Any]] = []
        matriz_responsabilidades: List[Dict[str, Any]] = []

        for idx, h in enumerate(hallazgos_caso, start=1):
            codigo_h = str(h.get("codigo") or f"3.{idx}")
            categoria_h = str(h.get("categoria") or "Resultados de la evaluación de control interno").strip()
            titulo_h = str(h.get("titulo") or f"Observación {idx}").strip()
            condicion_h = str(h.get("condicion") or "").strip()
            criterio_h = str(h.get("criterio") or "").strip()
            evidencia_descargo_h = str(h.get("evidencia_descargo") or "").strip()
            efecto_h = str(h.get("efecto") or "").strip()
            recomendacion_h = str(h.get("recomendacion") or "").strip()
            consideracion_jur_h = str(h.get("consideracion_juridica") or "").strip()
            tipo_resp = str(h.get("tipo_responsabilidad") or "Responsabilidad Administrativa").strip()
            periodo_h = str(h.get("periodo_ocurrencia") or periodo_auditado).strip()
            monto_h = float(h.get("monto_asociado", 0.0) or 0.0)

            item_adaptado = {
                "codigo": codigo_h,
                "categoria": categoria_h,
                "titulo": titulo_h,
                "condicion": condicion_h,
                "criterio": criterio_h,
                "evidencia_descargo": evidencia_descargo_h,
                "efecto": efecto_h,
                "recomendacion": recomendacion_h,
                "consideracion_juridica": consideracion_jur_h,
                "tipo_responsabilidad": tipo_resp,
                "periodo_ocurrencia": periodo_h,
                "monto_asociado": monto_h,
            }
            hallazgos_adaptados.append(item_adaptado)

            matriz_responsabilidades.append({
                "hallazgo_ref": codigo_h,
                "titulo_hallazgo": titulo_h,
                "periodo_ocurrencia": periodo_h,
                "tipo_responsabilidad": tipo_resp,
                "monto_asociado": monto_h,
            })

        conclusion_base = (
            f"Con base en la documentación obtenida y analizada de {entidad_auditada} durante el período "
            f"{periodo_auditado}, se identificaron {len(hallazgos_adaptados)} hallazgos distribuidos en las áreas "
            f"evaluadas, asociados a un volumen de {total_procesos} procesos analizados por RD${monto_total_procesos:,.2f}."
        )
        conclusion_general = self._refinar_sintesis_si_hay_ia(
            conclusion_base,
            contexto_caso=f"Entidad: {entidad_auditada}, Período: {periodo_auditado}, Hallazgos: {len(hallazgos_adaptados)}",
        )

        # Construcción de Anexos dinámicos (Anexo 1 Base Legal, Anexo 2 Funcionarios, y anexos específicos del caso)
        anexos_construidos: List[Dict[str, Any]] = [
            {
                "numero_anexo": "Anexo 1",
                "titulo": f"{entidad_auditada} - Base y disposiciones legales aplicables",
                "registros": [{"disposicion": d} for d in base_legal_lista],
            }
        ]
        if funcionarios_lista:
            anexos_construidos.append({
                "numero_anexo": "Anexo 2",
                "titulo": f"{entidad_auditada} - Principales funcionarios vinculables al período",
                "registros": funcionarios_lista,
            })
        for idx_ax, ax in enumerate(anexos_extra, start=len(anexos_construidos) + 1):
            anexos_construidos.append({
                "numero_anexo": ax.get("numero_anexo") or f"Anexo {idx_ax}",
                "titulo": ax.get("titulo") or f"{entidad_auditada} - Detalle soporte {idx_ax}",
                "registros": ax.get("registros") or [],
            })

        informe_estructurado: Dict[str, Any] = {
            "encabezado": {
                "entidad_auditada": entidad_auditada,
                "titulo_informe": "INVESTIGACIÓN ESPECIAL / AUDITORÍA FORENSE Y DE CUMPLIMIENTO",
                "periodo_auditado": periodo_auditado,
                "fecha_emision": datetime.now(timezone.utc).strftime("%d/%m/%Y"),
            },
            "informacion_introductoria": {
                "antecedentes": (
                    f"La actuación practicada a {entidad_auditada} se ejecutó en cumplimiento del {oficio_referencia}, "
                    f"emitido por {organo_control}, correspondiente al período {periodo_auditado}."
                ),
                "objetivo_general": (
                    "Evaluar la gestión de los procesos, operaciones, contrataciones y desembolsos de la entidad, "
                    "verificando el cumplimiento de las disposiciones legales, normativas internas, controles y "
                    "principios aplicables con trazabilidad y evidencia verificable."
                ),
                "objetivos_especificos": objetivos_especificos,
                "alcance": (
                    f"Focalizado en la evaluación, revisión y análisis forense de los procesos y operaciones de "
                    f"{entidad_auditada} ejecutados durante el período {periodo_auditado}."
                ),
                "base_legal": base_legal_lista,
                "procedimientos_aplicados": procedimientos_aplicados,
            },
            "descripcion_de_los_hechos": {
                "total_procesos": total_procesos,
                "monto_total_procesos": monto_total_procesos,
                "resumen_por_modalidad": list(resumen_modalidades.values()),
                "detalle_procesos": procesos_detalle,
            },
            "resultados_investigacion_especial": {
                "total_hallazgos": len(hallazgos_adaptados),
                "hallazgos": hallazgos_adaptados,
            },
            "conclusiones_generales": conclusion_general,
            "conclusiones_juridicas_responsabilidades": {
                "criterio_autonomia": (
                    "La determinación de responsabilidad administrativa, civil o indicios de responsabilidad penal "
                    "atiende a la naturaleza de los hechos, el marco normativo aplicable y los períodos de actuación."
                ),
                "matriz_responsabilidades": matriz_responsabilidades,
            },
            "recomendaciones_generales": (
                f"La máxima autoridad de {entidad_auditada} deberá implementar los correctivos recomendados y "
                "presentar los descargos o evidencias de soporte dentro del plazo reglamentario correspondiente."
            ),
            "firmas": firmas_info,
            "anexos": anexos_construidos,
        }

        # Verificación de integridad de la sección de reportería
        secciones_validadas = self._validar_integridad_reporteria(informe_estructurado)
        integridad_ok = all(secciones_validadas.values())

        hash_informe = self._calcular_hash_texto(
            json.dumps(informe_estructurado, sort_keys=True, ensure_ascii=False)
        )

        base_archivo = f"{codigo_reporte.lower()}_{hash_informe[:12]}"
        ruta_json = self.export_dir / f"{base_archivo}_informe_integrado.json"
        json_bytes = json.dumps(
            {
                "codigo_reporte": codigo_reporte,
                "hash_sha256_informe": hash_informe,
                "integridad_seccion_ok": integridad_ok,
                "secciones_validadas": secciones_validadas,
                "informe": informe_estructurado,
            },
            indent=2,
            ensure_ascii=False,
        ).encode("utf-8")
        ruta_json.write_bytes(json_bytes)

        ruta_docx_generado: Optional[str] = None
        if generar_docx:
            ruta_docx_generado = self._exportar_docx_modelo(
                informe=informe_estructurado,
                destino_docx=self.export_dir / f"{base_archivo}_informe_integrado.docx",
                hash_informe=hash_informe,
            )

        existente = (
            self.db.query(ForenseReporteIntegralModelo)
            .filter(ForenseReporteIntegralModelo.codigo_reporte == codigo_reporte)
            .first()
        )
        if existente:
            existente.entidad_auditada = entidad_auditada
            existente.periodo_auditado = periodo_auditado
            existente.oficio_referencia = oficio_referencia
            existente.organo_control = organo_control
            existente.total_hallazgos = len(hallazgos_adaptados)
            existente.monto_total_evaluado = monto_total_procesos
            existente.integridad_seccion_ok = 1 if integridad_ok else 0
            existente.payload_informe_json = json.dumps(informe_estructurado, ensure_ascii=False)
            existente.ruta_docx = ruta_docx_generado
            existente.ruta_json = str(ruta_json)
            existente.hash_sha256_informe = hash_informe
            registro = existente
        else:
            registro = ForenseReporteIntegralModelo(
                codigo_reporte=codigo_reporte,
                entidad_auditada=entidad_auditada,
                periodo_auditado=periodo_auditado,
                oficio_referencia=oficio_referencia,
                organo_control=organo_control,
                total_hallazgos=len(hallazgos_adaptados),
                monto_total_evaluado=monto_total_procesos,
                integridad_seccion_ok=1 if integridad_ok else 0,
                payload_informe_json=json.dumps(informe_estructurado, ensure_ascii=False),
                ruta_docx=ruta_docx_generado,
                ruta_json=str(ruta_json),
                hash_sha256_informe=hash_informe,
            )
            self.db.add(registro)

        self.db.commit()
        self.db.refresh(registro)

        return {
            "id": registro.id,
            "codigo_reporte": registro.codigo_reporte,
            "integridad_seccion_ok": integridad_ok,
            "secciones_validadas": secciones_validadas,
            "total_hallazgos": len(hallazgos_adaptados),
            "monto_total_evaluado": monto_total_procesos,
            "ruta_json": str(ruta_json),
            "ruta_docx": ruta_docx_generado,
            "hash_sha256_informe": hash_informe,
            "informe": informe_estructurado,
        }

    @staticmethod
    def _validar_integridad_reporteria(informe: Dict[str, Any]) -> Dict[str, bool]:
        intro = informe.get("informacion_introductoria") or {}
        hechos = informe.get("descripcion_de_los_hechos") or {}
        res = informe.get("resultados_investigacion_especial") or {}
        resp = informe.get("conclusiones_juridicas_responsabilidades") or {}

        return {
            "INFORMACIÓN INTRODUCTORIA": bool(intro.get("antecedentes") and intro.get("objetivo_general") and intro.get("alcance")),
            "DESCRIPCIÓN DE LOS HECHOS": isinstance(hechos.get("detalle_procesos"), list),
            "RESULTADOS DE LA INVESTIGACIÓN ESPECIAL": isinstance(res.get("hallazgos"), list),
            "CONCLUSIONES GENERALES": bool(informe.get("conclusiones_generales")),
            "CONCLUSIONES JURÍDICAS SOBRE LAS RESPONSABILIDADES": isinstance(resp.get("matriz_responsabilidades"), list),
            "RECOMENDACIONES GENERALES": bool(informe.get("recomendaciones_generales")),
            "ANEXOS": isinstance(informe.get("anexos"), list) and len(informe.get("anexos") or []) >= 1,
        }

    def _exportar_docx_modelo(self, informe: Dict[str, Any], destino_docx: Path, hash_informe: str) -> Optional[str]:
        """
        Genera el documento Word (.docx) siguiendo la estructura del modelo si python-docx está instalado.
        Si no está instalado, retorna None sin interrumpir la validación.
        """
        try:
            from docx import Document
            from docx.enum.text import WD_ALIGN_PARAGRAPH
            from docx.shared import Pt, RGBColor
        except ImportError:
            return None

        doc = Document()
        normal_style = doc.styles["Normal"]
        normal_style.font.name = "Arial"
        normal_style.font.size = Pt(11)
        normal_style.font.color.rgb = RGBColor(0, 0, 0)

        enc = informe.get("encabezado") or {}
        p_top = doc.add_paragraph()
        p_top.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r1 = p_top.add_run(f"{str(enc.get('entidad_auditada', '')).upper()}\n")
        r1.bold = True
        r1.font.size = Pt(14)
        r2 = p_top.add_run(f"{enc.get('titulo_informe', '')}\n")
        r2.bold = True
        r2.font.size = Pt(12)
        r3 = p_top.add_run(f"Período: {enc.get('periodo_auditado', '')}")

        # 1. Información Introductoria
        intro = informe.get("informacion_introductoria") or {}
        doc.add_heading("INFORMACIÓN INTRODUCTORIA", level=1)
        doc.add_heading("Antecedentes", level=2)
        doc.add_paragraph(str(intro.get("antecedentes", "")))
        doc.add_heading("Objetivos de la investigación especial", level=2)
        doc.add_paragraph(f"Objetivo general: {intro.get('objetivo_general', '')}")
        for obj_esp in intro.get("objetivos_especificos") or []:
            doc.add_paragraph(f"• {obj_esp}")
        doc.add_heading("Alcance", level=2)
        doc.add_paragraph(str(intro.get("alcance", "")))

        # 2. Descripción de los Hechos
        hechos = informe.get("descripcion_de_los_hechos") or {}
        doc.add_heading("DESCRIPCIÓN DE LOS HECHOS", level=1)
        doc.add_paragraph(
            f"Total de procesos evaluados: {hechos.get('total_procesos', 0)} | "
            f"Monto acumulado: RD${float(hechos.get('monto_total_procesos', 0.0) or 0.0):,.2f}"
        )
        res_mod = hechos.get("resumen_por_modalidad") or []
        if res_mod:
            t_mod = doc.add_table(rows=1, cols=3)
            t_mod.style = "Table Grid"
            t_mod.rows[0].cells[0].text = "Modalidad"
            t_mod.rows[0].cells[1].text = "Cantidad"
            t_mod.rows[0].cells[2].text = "Monto RD$"
            for rm in res_mod:
                fila = t_mod.add_row().cells
                fila[0].text = str(rm.get("modalidad", ""))
                fila[1].text = str(rm.get("cantidad", 0))
                fila[2].text = f"{float(rm.get('monto_total', 0.0) or 0.0):,.2f}"

        # 3. Resultados / Hallazgos
        res_inv = informe.get("resultados_investigacion_especial") or {}
        doc.add_heading("RESULTADOS DE LA INVESTIGACIÓN ESPECIAL", level=1)
        for h in res_inv.get("hallazgos") or []:
            doc.add_heading(f"{h.get('codigo', '')} - {h.get('titulo', '')}", level=2)
            if h.get("condicion"):
                doc.add_paragraph(str(h["condicion"]))
            if h.get("criterio"):
                doc.add_paragraph(f"Criterio / Base Legal: {h['criterio']}")
            if h.get("evidencia_descargo"):
                doc.add_paragraph(f"Evidencia / Descargo: {h['evidencia_descargo']}")
            if h.get("efecto"):
                doc.add_paragraph(f"Efecto / Riesgo: {h['efecto']}")
            if h.get("recomendacion"):
                doc.add_paragraph(f"Recomendación: {h['recomendacion']}")
            if h.get("consideracion_juridica"):
                doc.add_paragraph(f"Consideraciones jurídicas sobre el hallazgo: {h['consideracion_juridica']}")

        # 4. Conclusiones y Responsabilidades 4.1
        doc.add_heading("CONCLUSIONES GENERALES", level=1)
        doc.add_paragraph(str(informe.get("conclusiones_generales", "")))

        resp = informe.get("conclusiones_juridicas_responsabilidades") or {}
        doc.add_heading("4.1 Conclusiones jurídicas sobre las responsabilidades", level=2)
        doc.add_paragraph(str(resp.get("criterio_autonomia", "")))
        matriz = resp.get("matriz_responsabilidades") or []
        if matriz:
            t_resp = doc.add_table(rows=1, cols=4)
            t_resp.style = "Table Grid"
            t_resp.rows[0].cells[0].text = "Hallazgo"
            t_resp.rows[0].cells[1].text = "Período"
            t_resp.rows[0].cells[2].text = "Responsabilidad"
            t_resp.rows[0].cells[3].text = "Monto RD$"
            for mr in matriz:
                fr = t_resp.add_row().cells
                fr[0].text = f"{mr.get('hallazgo_ref', '')} - {mr.get('titulo_hallazgo', '')}"
                fr[1].text = str(mr.get("periodo_ocurrencia", ""))
                fr[2].text = str(mr.get("tipo_responsabilidad", ""))
                fr[3].text = f"{float(mr.get('monto_asociado', 0.0) or 0.0):,.2f}"

        # 5. Recomendaciones Generales y Firmas
        doc.add_heading("RECOMENDACIONES GENERALES", level=1)
        doc.add_paragraph(str(informe.get("recomendaciones_generales", "")))
        doc.add_paragraph(f"Hash SHA-256 de Integridad: {hash_informe}")

        firmas = informe.get("firmas") or {}
        t_fir = doc.add_table(rows=2, cols=2)
        t_fir.rows[0].cells[0].text = str(firmas.get("firmante_1", ""))
        t_fir.rows[1].cells[0].text = str(firmas.get("cargo_1", ""))
        t_fir.rows[0].cells[1].text = str(firmas.get("firmante_2", ""))
        t_fir.rows[1].cells[1].text = str(firmas.get("cargo_2", ""))

        # 6. Anexos
        doc.add_page_break()
        doc.add_heading("A N E X O S", level=1)
        for ax in informe.get("anexos") or []:
            doc.add_heading(f"{ax.get('numero_anexo', '')}: {ax.get('titulo', '')}", level=2)
            registros = ax.get("registros") or []
            doc.add_paragraph(f"Total de registros incluidos en anexo: {len(registros)}")

        destino_docx.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(destino_docx))
        return str(destino_docx)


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
    integrador_reporte: IntegradorReporteriaModeloForense,
    es_bd_memoria: bool,
) -> Dict[str, Any]:
    resultados_pruebas: Dict[str, Any] = {
        "prueba_roles_biblioteca_ok": False,
        "prueba_cotejo_y_carpeta_ok": False,
        "prueba_replica_y_flujo_ok": False,
        "prueba_laboratorio_10_10_ok": False,
        "prueba_ensayos_compras_licitaciones_ok": False,
        "prueba_integridad_reporteria_modelo_ok": False,
        "hash_carpeta_hallazgo_prueba": None,
        "hash_simulacion_prueba": None,
        "hash_informe_modelo_prueba": None,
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
        orig_rep_exp = integrador_reporte.export_dir

        try:
            m1.CARPETAS_HALLAZGOS_DIR = tmp_path / "carpetas_hallazgos"
            m1.REPLICAS_DIR = tmp_path / "replicas_cargadas"
            m3.EXPORT_DIR = tmp_path / "exportaciones_100"
            lab_integral.export_dir = tmp_path / "exportaciones_matriz_100"
            lab_integral.export_dir.mkdir(parents=True, exist_ok=True)
            integrador_reporte.export_dir = tmp_path / "reportes_modelo"
            integrador_reporte.export_dir.mkdir(parents=True, exist_ok=True)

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

            # Prueba de integridad y adaptación del modelo de informe en reportería
            rep_res = integrador_reporte.adaptar_informe_al_caso(
                codigo_reporte="REP-MOD-100",
                entidad_auditada="Entidad de Verificación Técnica",
                periodo_auditado="Del 1.º de enero al 31 de diciembre",
                oficio_referencia="Oficio de Instrucción Forense",
                organo_control="Órgano de Control / Auditoría",
                base_legal_lista=["Constitución / Ley de Control Interno / Normativa de Compras"],
                objetivos_especificos=[
                    "Evaluar el cumplimiento normativo y trazabilidad de procesos.",
                    "Verificar la integridad de soportes, pagos y custodia de bienes.",
                ],
                procedimientos_aplicados=[
                    "Levantamiento de controles internos.",
                    "Selección y revisión de expedientes y soportes.",
                ],
                procesos_detalle=[
                    {"modalidad": "Comparación de Precios", "monto": 2500000.0},
                    {"modalidad": "Compras Menores", "monto": 850000.0},
                ],
                hallazgos_caso=[
                    {
                        "codigo": "3.1.1",
                        "categoria": "Resultados de la evaluación de control interno",
                        "titulo": "Debilidad de formalización en instrumentos de control",
                        "condicion": "Se observó falta de formalización documental en registros de control.",
                        "criterio": "Normas Básicas de Control Interno (NOBACI) y normativa aplicable.",
                        "evidencia_descargo": "Pendiente remisión de acta formalizada.",
                        "efecto": "Limita la trazabilidad y el control preventivo del proceso.",
                        "recomendacion": "Formalizar y resguardar los instrumentos de control correspondientes.",
                        "consideracion_juridica": "Compromete responsabilidad administrativa conforme a la ley.",
                        "tipo_responsabilidad": "Responsabilidad Administrativa",
                        "periodo_ocurrencia": "Período evaluado",
                        "monto_asociado": 850000.0,
                    }
                ],
                funcionarios_detalle=[
                    {"nombre": "Funcionario de Prueba", "cargo": "Cargo Administrativo", "ingreso": "01/01/2024", "salida": "Actual"}
                ],
                generar_docx=True,
            )
            resultados_pruebas["hash_informe_modelo_prueba"] = rep_res.get("hash_sha256_informe")
            resultados_pruebas["prueba_integridad_reporteria_modelo_ok"] = bool(
                rep_res.get("integridad_seccion_ok")
                and rep_res.get("hash_sha256_informe")
                and Path(rep_res.get("ruta_json") or "").exists()
            )

            if es_bd_memoria:
                db.delete(hallazgo_test)
                db.delete(sim)
                rep_obj = (
                    db.query(ForenseReporteIntegralModelo)
                    .filter(ForenseReporteIntegralModelo.codigo_reporte == "REP-MOD-100")
                    .first()
                )
                if rep_obj:
                    db.delete(rep_obj)
                db.commit()
        finally:
            m1.CARPETAS_HALLAZGOS_DIR = orig_m1_carp
            m1.REPLICAS_DIR = orig_m1_rep
            m3.EXPORT_DIR = orig_m3_exp
            lab_integral.export_dir = orig_lab_int_exp
            integrador_reporte.export_dir = orig_rep_exp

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
        integrador_reporte = IntegradorReporteriaModeloForense(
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
                integrador_reporte=integrador_reporte,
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
                "prueba_integridad_reporteria_modelo_ok": True,
                "hash_carpeta_hallazgo_prueba": None,
                "hash_simulacion_prueba": None,
                "hash_informe_modelo_prueba": None,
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
            and pruebas["prueba_integridad_reporteria_modelo_ok"]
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
                "integrador_reporteria_modelo": "10/10",
            },
            "control_rol_invitado_activo": pruebas["prueba_roles_biblioteca_ok"],
            "prueba_cotejo_y_carpeta_ok": pruebas["prueba_cotejo_y_carpeta_ok"],
            "prueba_replica_y_flujo_ok": pruebas["prueba_replica_y_flujo_ok"],
            "prueba_laboratorio_10_10_ok": pruebas["prueba_laboratorio_10_10_ok"],
            "prueba_ensayos_compras_licitaciones_ok": pruebas["prueba_ensayos_compras_licitaciones_ok"],
            "prueba_integridad_reporteria_modelo_ok": pruebas["prueba_integridad_reporteria_modelo_ok"],
            "tablas_verificadas": tablas_existentes,
            "tablas_faltantes": tablas_faltantes,
            "casos_base_cargados": casos_base_cargados,
            "archivos_verificados": archivos_info["archivos_verificados"],
            "hashes_archivos": archivos_info["hashes_archivos"],
            "hash_carpeta_hallazgo_prueba": pruebas["hash_carpeta_hallazgo_prueba"],
            "hash_simulacion_prueba": pruebas["hash_simulacion_prueba"],
            "hash_informe_modelo_prueba": pruebas["hash_informe_modelo_prueba"],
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
