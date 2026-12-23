"""抽出結果を保持する中間データ構造。設計は Issue C で行う。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class SceneData:
    """シーン全体の中間表現。詳細フィールドは Issue C で定義する。"""

    objects: list[object] = field(default_factory=list)
