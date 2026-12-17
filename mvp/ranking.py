"""Explicit content baseline using the LR5 registry."""
from lab5.participants.ml.code.model_registry import (
    ModelRegistry, ModelLoader, ModelCache, LRUEvictionStrategy, InMemoryMinIOStorage)

VERSION = "walk-v1"
storage = InMemoryMinIOStorage()
storage.publish(VERSION, {"match": 0.8, "free": 0.2})
registry = ModelRegistry(storage, ModelLoader(), ModelCache(8192, LRUEvictionStrategy()))
registry.poll_once()
model = registry.get_active_model()


def rank(row, interests):
    match = row['category'] in interests
    free = row['price'] == 0
    score = model.predict({'match': float(match), 'free': float(free)})
    reason = ('Ваш интерес: ' if match else 'Для разнообразия: ') + row['category']
    return score, reason + (' · бесплатно' if free else '')
