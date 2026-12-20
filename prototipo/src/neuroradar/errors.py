"""Errores recuperables del prototipo. Los mensajes están pensados para la interfaz."""


class NeuroRadarError(Exception):
    codigo = "error"


class EntradaInvalida(NeuroRadarError):
    codigo = "entrada_invalida"


class LimiteExcedido(NeuroRadarError):
    codigo = "limite"


class RutaInsegura(NeuroRadarError):
    codigo = "ruta_insegura"


class ConfiguracionIncompatible(NeuroRadarError):
    codigo = "configuracion_incompatible"


class AlineacionInvalida(NeuroRadarError):
    codigo = "alineacion_invalida"


class HardwarePendiente(NeuroRadarError):
    codigo = "hardware_pendiente"


class ProtocoloEvaluacion(NeuroRadarError):
    codigo = "protocolo_evaluacion"


class ModeloIncompatible(NeuroRadarError):
    codigo = "modelo_incompatible"


class SoporteEdfNoDisponible(NeuroRadarError):
    codigo = "edf_no_disponible"
