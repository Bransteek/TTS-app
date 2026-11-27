"""Traducción local inglés→español."""
from __future__ import annotations

from dataclasses import dataclass

from .engine import LocalTranslator
from .model_manager import TranslationModelManager


@dataclass
class TranslationTools:
    """Lo que la app monta una vez y comparten controlador, ventana y configuración."""

    manager: TranslationModelManager
    translator: LocalTranslator
