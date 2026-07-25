from app.adapters.base import SourceAdapter


class AdapterRegistry:
    def __init__(self) -> None:
        self._by_source: dict[str, SourceAdapter] = {}
        self._by_name: dict[str, SourceAdapter] = {}

    def register(self, adapter: SourceAdapter, adapter_name: str | None = None) -> None:
        name = adapter_name or adapter.__class__.__name__
        if adapter.source_name in self._by_source:
            raise ValueError(f"source already registered: {adapter.source_name}")
        if name in self._by_name:
            raise ValueError(f"adapter already registered: {name}")
        self._by_source[adapter.source_name] = adapter
        self._by_name[name] = adapter

    def get(self, name: str) -> SourceAdapter:
        try:
            return self._by_source.get(name) or self._by_name[name]
        except KeyError as exc:
            raise KeyError(f"unknown source or adapter: {name}") from exc

    def list(self) -> list[SourceAdapter]:
        return list(self._by_source.values())
