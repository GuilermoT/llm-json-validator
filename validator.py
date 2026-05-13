import json
import logging
import os
import uuid

# ── Logging setup ──────────────────────────────────────────────────────────────
LOGGER = logging.getLogger("validator")
_mode = os.getenv("MODE", "dev")
_level = logging.DEBUG if _mode == "dev" else logging.INFO
logging.basicConfig(level=_level, format="%(levelname)s  %(message)s")


def try_fix_truncated(raw: str) -> str:
    """
    Intenta cerrar un JSON truncado añadiendo los corchetes/llaves que faltan.
    Ejemplo: '{"ok":true,"data":{"answer":"hola"' → añade '}}' al final.
    """
    s = raw.strip()
    opens_square = s.count('[') - s.count(']')
    opens_curly  = s.count('{') - s.count('}')
    if opens_square > 0 or opens_curly > 0:
        s += ']' * max(opens_square, 0) + '}' * max(opens_curly, 0)
    return s


def new_request_id() -> str:
    """Genera un ID corto para trazar cada petición."""
    return str(uuid.uuid4())[:8]


def clip(s: str, n: int = 200) -> str:
    """Recorta un string para los logs (nunca loguear datos sensibles completos)."""
    s = str(s).replace("\n", " ")
    return s if len(s) <= n else s[:n] + "…"


# ── Validador ──────────────────────────────────────────────────────────────────

def validate_output(raw: str, request_id: str = None) -> tuple:
    """
    Valida la salida del modelo.

    Devuelve (ok: bool, result: dict | None, error: str | None).
    Nunca lanza excepción: siempre retorna un error estándar si algo falla.
    """
    rid = request_id or new_request_id()

    # ── Paso 1: parseo JSON ────────────────────────────────────────────────────
    LOGGER.debug("[%s] intento parsear JSON: %s", rid, clip(raw, 100))

    # Limpiar bloques ```json ... ``` si el modelo los añade
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        lines = [l for l in lines if not l.strip().startswith("```")]
        cleaned = "\n".join(lines).strip()

    # Intentar cerrar JSON truncado
    cleaned = try_fix_truncated(cleaned)

    try:
        obj = json.loads(cleaned)
    except Exception as e:
        err = f"json_parse_error: {e}"
        LOGGER.debug("[%s] FAIL parse: %s", rid, err)
        LOGGER.info("[%s] ERROR:%s", rid, err)
        return False, None, err

    # ── Paso 2: estructura base ────────────────────────────────────────────────
    if not isinstance(obj, dict):
        err = "not_a_dict"
        LOGGER.debug("[%s] FAIL estructura: %s", rid, err)
        LOGGER.info("[%s] ERROR:%s", rid, err)
        return False, None, err

    if "ok" not in obj or "data" not in obj:
        err = "missing_ok_or_data"
        LOGGER.debug("[%s] FAIL estructura: %s", rid, err)
        LOGGER.info("[%s] ERROR:%s", rid, err)
        return False, None, err

    if not isinstance(obj["ok"], bool):
        err = "ok_not_bool"
        LOGGER.debug("[%s] FAIL tipo: %s (valor=%s)", rid, err, obj["ok"])
        LOGGER.info("[%s] ERROR:%s", rid, err)
        return False, None, err

    data = obj["data"]
    if not isinstance(data, dict):
        err = "data_not_dict"
        LOGGER.debug("[%s] FAIL tipo: %s", rid, err)
        LOGGER.info("[%s] ERROR:%s", rid, err)
        return False, None, err

    # ── Paso 3: claves obligatorias ────────────────────────────────────────────
    required = ["answer", "confidence", "actions", "error"]
    for k in required:
        if k not in data:
            err = f"missing_field:{k}"
            LOGGER.debug("[%s] FAIL campo faltante: %s", rid, err)
            LOGGER.info("[%s] ERROR:%s", rid, err)
            return False, None, err

    # ── Paso 4: tipos ──────────────────────────────────────────────────────────
    if not isinstance(data["answer"], str):
        err = "answer_not_str"
        LOGGER.debug("[%s] FAIL tipo: %s", rid, err)
        LOGGER.info("[%s] ERROR:%s", rid, err)
        return False, None, err

    conf = data["confidence"]
    if not isinstance(conf, (int, float)) or isinstance(conf, bool):
        err = "confidence_not_number"
        LOGGER.debug("[%s] FAIL tipo: %s (valor=%s)", rid, err, conf)
        LOGGER.info("[%s] ERROR:%s", rid, err)
        return False, None, err

    if conf < 0 or conf > 1:
        err = "confidence_out_of_range"
        LOGGER.debug("[%s] FAIL rango: %s (valor=%s)", rid, err, conf)
        LOGGER.info("[%s] ERROR:%s", rid, err)
        return False, None, err

    if not isinstance(data["actions"], list):
        err = "actions_not_list"
        LOGGER.debug("[%s] FAIL tipo: %s", rid, err)
        LOGGER.info("[%s] ERROR:%s", rid, err)
        return False, None, err

    if not all(isinstance(x, str) for x in data["actions"]):
        err = "actions_not_list_of_str"
        LOGGER.debug("[%s] FAIL tipo: %s", rid, err)
        LOGGER.info("[%s] ERROR:%s", rid, err)
        return False, None, err

    if data["error"] is not None and not isinstance(data["error"], str):
        err = "error_not_str_or_null"
        LOGGER.debug("[%s] FAIL tipo: %s", rid, err)
        LOGGER.info("[%s] ERROR:%s", rid, err)
        return False, None, err

    # ── Todo OK ────────────────────────────────────────────────────────────────
    LOGGER.debug("[%s] validación OK", rid)
    LOGGER.info("[%s] OK", rid)
    return True, obj, None


# ── Uso directo ────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    # Prueba rápida
    test_cases = [
        # Caso válido
        '{"ok": true, "data": {"answer": "Hola", "confidence": 0.9, "actions": ["paso 1"], "error": null}}',
        # JSON roto
        '{"ok": true, "data": {',
        # Falta campo
        '{"ok": true, "data": {"answer": "Hola", "confidence": 0.9, "actions": []}}',
        # confidence fuera de rango
        '{"ok": true, "data": {"answer": "Hola", "confidence": 1.5, "actions": [], "error": null}}',
        # Con bloque markdown
        '```json\n{"ok": true, "data": {"answer": "test", "confidence": 0.8, "actions": [], "error": null}}\n```',
    ]

    for i, raw in enumerate(test_cases, 1):
        rid = new_request_id()
        ok, result, err = validate_output(raw, rid)
        status = "✅ OK" if ok else f"❌ FAIL ({err})"
        print(f"Test {i}: {status}")
