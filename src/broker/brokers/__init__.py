"""Conectores de broker: interfaz común + implementaciones.

Sirve para que el agente opere sin depender de un broker concreto: una interfaz
común (`base.py`) y conectores intercambiables. En la v1, un broker simulado propio
(`simulated.py`); en la v3, la cuenta demo de eToro.

# TODO (v3): implementar el conector de la cuenta demo de eToro.
"""
