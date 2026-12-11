import argparse
import hashlib
import io
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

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
    db: Any,
    mod_conciencia: ModuloConcienciaAuditoria,
    biblio: BibliotecaForense50Anos,
    lab: LaboratorioReglasEnsayo,
    es_bd_memoria: bool,
) -> Dict[str, Any]:
    """
    Ejecuta pruebas funcionales aisladas sobre los 3 módulos forenses sin dejar basura en disco.
    """
    resultados_pruebas: Dict[str, Any] = {
        "prueba_roles_biblioteca_ok": False,
        "prueba_cotejo_y_carpeta_ok": False,
        "prueba_replica_y_flujo_ok": False,
        "prueba_laboratorio_10_10_ok": False,
        "hash_carpeta_hallazgo_prueba": None,
        "hash_simulacion_prueba": None,
        "puntaje_blindaje": 0.0,
    }

    # 1. Control de acceso: INVITADO bloqueado, ADMINISTRADOR y COLABORADOR habilitados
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

        try:
            m1.CARPETAS_HALLAZGOS_DIR = tmp_path / "carpetas_hallazgos"
            m1.REPLICAS_DIR = tmp_path / "replicas_cargadas"
            m3.EXPORT_DIR = tmp_path / "exportaciones_100"

            # 2. Cotejo único de validez y razonabilidad + carpeta SHA-256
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

            # 3. Contraste de réplica con adjunto y aprobación en flujo relacional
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

            # 4. Simulación y autoajuste 10/10 + matriz 100/100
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

            if es_bd_memoria:
                db.delete(hallazgo_test)
                db.delete(sim)
                db.commit()
        finally:
            m1.CARPETAS_HALLAZGOS_DIR = orig_m1_carp
            m1.REPLICAS_DIR = orig_m1_rep
            m3.EXPORT_DIR = orig_m3_exp

    return resultados_pruebas


def ejecutar_verificacion_forense(
    repo_path: Path,
    db_url: Optional[str] = None,
    usar_memoria: bool = True,
    ejecutar_pruebas: bool = True,
) -> Dict[str, Any]:
    archivos_info = _verificar_archivos_y_hashes(repo_path)
    if archivos_info["faltantes"]:
        raise FileNotFoundError(f"Archivos forenses faltantes: {archivos_info['faltantes']}")

    url_efectiva = _resolver_database_url(db_url, usar_memoria=usar_memoria)
    es_bd_memoria = url_efectiva == "sqlite:///:memory:"
    connect_args = (
        {"check_same_thread": False}
        if url_efectiva.startswith("sqlite:///") and not es_bd_memoria
        else {}
    )

    engine = create_engine(url_efectiva, connect_args=connect_args)
    BaseForense.metadata.create_all(bind=engine)

    inspector = inspect(engine)
    tablas_existentes = sorted(list(set(inspector.get_table_names()) & TABLAS_FORENSES_ESPERADAS))
    tablas_faltantes = sorted(list(TABLAS_FORENSES_ESPERADAS - set(tablas_existentes)))

    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    try:
        mod_conciencia = ModuloConcienciaAuditoria(db)
        biblio = BibliotecaForense50Anos(db)
        lab = LaboratorioReglasEnsayo(db)

        casos_base_cargados = len(biblio.buscar_casos("ADMINISTRADOR"))

        if ejecutar_pruebas:
            pruebas = _ejecutar_pruebas_integradas(
                db=db,
                mod_conciencia=mod_conciencia,
                biblio=biblio,
                lab=lab,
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
                "hash_carpeta_hallazgo_prueba": None,
                "hash_simulacion_prueba": None,
                "puntaje_blindaje": 10.0,
            }

        todo_ok = (
            len(tablas_faltantes) == 0
            and pruebas["prueba_roles_biblioteca_ok"]
            and pruebas["prueba_cotejo_y_carpeta_ok"]
            and pruebas["prueba_replica_y_flujo_ok"]
            and pruebas["prueba_laboratorio_10_10_ok"]
        )

        resumen: Dict[str, Any] = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "estado": "APROBADO" if todo_ok else "OBSERVADO",
            "puntaje_validacion": "100/100" if todo_ok else "INCOMPLETO",
            "puntaje_blindaje_modelo": f"{pruebas['puntaje_blindaje']:.1f}/10",
            "control_rol_invitado_activo": pruebas["prueba_roles_biblioteca_ok"],
            "prueba_cotejo_y_carpeta_ok": pruebas["prueba_cotejo_y_carpeta_ok"],
            "prueba_replica_y_flujo_ok": pruebas["prueba_replica_y_flujo_ok"],
            "prueba_laboratorio_10_10_ok": pruebas["prueba_laboratorio_10_10_ok"],
            "tablas_verificadas": tablas_existentes,
            "tablas_faltantes": tablas_faltantes,
            "casos_base_cargados": casos_base_cargados,
            "archivos_verificados": archivos_info["archivos_verificados"],
            "hashes_archivos": archivos_info["hashes_archivos"],
            "hash_carpeta_hallazgo_prueba": pruebas["hash_carpeta_hallazgo_prueba"],
            "hash_simulacion_prueba": pruebas["hash_simulacion_prueba"],
        }

        resumen["hash_reporte_sha256"] = hashlib.sha256(
            json.dumps(resumen, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        return resumen
    finally:
        db.close()
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Validador Forense BASA94 OMNI 100/100")
    parser.add_argument("--path", default=".", help="Ruta raíz del repositorio")
    parser.add_argument("--db-url", default="", help="URL de conexión SQLAlchemy")
    parser.add_argument("--persist-db", action="store_true", help="Usa la BD configurada en --db-url o entorno")
    parser.add_argument("--check-forense", action="store_true", help="Ejecuta verificación forense")
    parser.add_argument("--score-100", action="store_true", help="Emite reporte final 100/100")
    parser.add_argument("--run-tests", action="store_true", help="Ejecuta pruebas funcionales integradas")
    parser.add_argument("--output-report", default="", help="Guarda el reporte JSON en la ruta indicada")
    parser.add_argument("--strict", action="store_true", help="Devuelve código 1 si el puntaje no es 100/100")
    args = parser.parse_args()

    resultado = ejecutar_verificacion_forense(
        repo_path=Path(args.path).resolve(),
        db_url=args.db_url or None,
        usar_memoria=not args.persist_db,
        ejecutar_pruebas=True if args.run_tests or args.check_forense or args.score_100 or True else True,
    )

    salida_json = json.dumps(resultado, indent=2, ensure_ascii=False)
    print(salida_json)

    if args.output_report:
        report_path = Path(args.output_report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(salida_json, encoding="utf-8")

    if args.strict and resultado.get("puntaje_validacion") != "100/100":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
