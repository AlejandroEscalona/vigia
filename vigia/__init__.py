"""Vigía · panel de salud, seguridad y cumplimiento para el Ayuntamiento."""

__version__ = "1.0.0"

# Orden de gravedad: sirve para calcular el peor estado y para enrutar notificaciones.
STATUS_RANK = {"ok": 0, "unknown": 1, "warn": 2, "crit": 3}
STATUS_LABEL = {"ok": "OK", "unknown": "SIN DATOS", "warn": "AVISO", "crit": "CRÍTICO"}
STATUS_EMOJI = {"ok": "✅", "unknown": "❔", "warn": "⚠️", "crit": "🔴"}


def worst(statuses):
    """Devuelve el estado más grave de una lista."""
    result = "ok"
    for s in statuses:
        if STATUS_RANK.get(s, 1) > STATUS_RANK[result]:
            result = s
    return result

