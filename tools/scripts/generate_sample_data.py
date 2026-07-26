"""2 ツール共通の動作確認用サンプルデータを生成する。

店舗振り分けツール（store-sorter）と顔写真ピッカー（face-picker）は前後工程の
関係にあり、同じフォルダを使う。生成するのは **振り分け前** の状態:

    tools/sample_data/
      出店者名簿_サンプル.xlsx    店舗名マスター（50 件）
      たこ焼き山田_01.jpg          平置きの画像（<店舗名>_<連番>.<拡張子>）
      たこ焼き山田_02.jpg
      ...

store-sorter を実行すると同じフォルダ内に ``<店舗名>/画像...`` が作られ、
それがそのまま face-picker の入力になる。

判定が割れるように、両ツール向けのケースを意図的に混ぜてある。

store-sorter（ファイル名 → マスター照合）:
  - 確定: マスターと完全一致
  - 曖昧: 誤字・表記ゆれ（一致度 75〜92 に落ちる）
  - 不明: マスターに無い店舗

face-picker（フォルダ内の画像 → 顔写真の判定）:
  - きれいな証明写真が 1 枚（自動確定を期待）
  - 顔が小さい／端に寄っている／背景が雑多（未解決になりやすい）
  - 顔写真が 2 枚（複数候補 → 最有力を自動採用）
  - 顔なし（手動でも選べないケースの表示確認）

使い方（tools/ 直下から実行）:
    face-picker\\.venv\\Scripts\\python.exe scripts\\generate_sample_data.py
      [--out sample_data]
"""

from __future__ import annotations

import argparse
import random
import shutil
import sys
from pathlib import Path
from typing import List, NamedTuple

# 合成画像の部品は face-picker 側の tests と共用のため、あちらに置いたまま参照する。
TOOLS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS_DIR / "face-picker"))

from scripts import synthetic  # noqa: E402

MASTER_FILENAME = "出店者名簿_サンプル.xlsx"
MASTER_SHEET = "出店者名簿"


class Store(NamedTuple):
    """1 店舗分の生成条件。

    Attributes
    ----------
    master
        Excel マスターに載せる正式名称。``None`` ならマスターに載せない（不明ケース）。
    filename
        画像ファイル名に使う店舗名。``master`` と違えると誤字ケースになる。
    faces
        face-picker 向けの顔写真の入り方。
        ``one`` / ``hard`` / ``two`` / ``none``
    """

    master: "str | None"
    filename: str
    faces: str


# マスター 50 件。うち一部はファイル名側を誤字にして曖昧ケースを作る。
# faces の配分: one を厚めにしつつ、hard / two / none を各数件混ぜる。
STORES: List[Store] = [
    # --- 確定（ファイル名がマスターと完全一致）---
    Store("たこ焼き山田", "たこ焼き山田", "one"),
    Store("やきとり鳥辰", "やきとり鳥辰", "one"),
    Store("手作りたい焼き福", "手作りたい焼き福", "one"),
    Store("冷やしきゅうり浅漬け", "冷やしきゅうり浅漬け", "one"),
    Store("本格石窯ピザ", "本格石窯ピザ", "one"),
    Store("揚げたてコロッケ屋", "揚げたてコロッケ屋", "hard"),
    Store("牛タン串焼き", "牛タン串焼き", "one"),
    Store("北海道ジンギスカン", "北海道ジンギスカン", "one"),
    Store("自家製ソーセージ", "自家製ソーセージ", "two"),
    Store("生ビアガーデン八王子", "生ビアガーデン八王子", "one"),
    Store("手打ちそば匠", "手打ちそば匠", "one"),
    Store("もつ煮込み屋台", "もつ煮込み屋台", "none"),
    Store("アメリカンドッグ専門", "アメリカンドッグ専門", "one"),
    Store("クレープ屋ふわり", "クレープ屋ふわり", "one"),
    Store("焼きそば専門ハチマル", "焼きそば専門ハチマル", "one"),
    Store("お好み焼きたこ玉", "お好み焼きたこ玉", "hard"),
    Store("串カツ道場", "串カツ道場", "one"),
    Store("餃子の王さま", "餃子の王さま", "one"),
    Store("綿菓子ふわふわ堂", "綿菓子ふわふわ堂", "one"),
    Store("りんご飴専門店", "りんご飴専門店", "two"),
    Store("揚げパン屋さん", "揚げパン屋さん", "one"),
    Store("焼きとうもろこし", "焼きとうもろこし", "one"),
    Store("生搾りレモネード", "生搾りレモネード", "one"),
    Store("手作りコロッケパン", "手作りコロッケパン", "none"),
    Store("海鮮丼まつり", "海鮮丼まつり", "one"),
    Store("焼き鳥バル鳥友", "焼き鳥バル鳥友", "one"),
    Store("チーズハットグ屋台", "チーズハットグ屋台", "hard"),
    Store("タピオカドリンク楽", "タピオカドリンク楽", "one"),
    Store("唐揚げ丼屋", "唐揚げ丼屋", "one"),
    Store("ホルモン焼き満腹", "ホルモン焼き満腹", "one"),
    Store("屋台ラーメン一番", "屋台ラーメン一番", "one"),
    Store("フランクフルト大王", "フランクフルト大王", "two"),
    Store("スイートポテト専門", "スイートポテト専門", "one"),
    Store("アイスクリーム氷菓", "アイスクリーム氷菓", "one"),
    Store("手焼きせんべい本舗", "手焼きせんべい本舗", "one"),
    Store("焼き鮎の里", "焼き鮎の里", "one"),
    Store("けんちん汁の会", "けんちん汁の会", "one"),
    Store("地元野菜直売", "地元野菜直売", "hard"),
    Store("肉巻きおにぎり屋", "肉巻きおにぎり屋", "one"),
    Store("冷やしパイン専門", "冷やしパイン専門", "one"),
    Store("抹茶ラテスタンド", "抹茶ラテスタンド", "one"),
    Store("揚げ団子みたらし", "揚げ団子みたらし", "none"),
    Store("ジャンボ餃子屋台", "ジャンボ餃子屋台", "one"),
    Store("とうもろこし天ぷら", "とうもろこし天ぷら", "one"),
    Store("生ジュース果実堂", "生ジュース果実堂", "one"),
    Store("焼き牡蠣屋台", "焼き牡蠣屋台", "one"),
    # --- 曖昧（ファイル名に誤字・表記ゆれ。マスターには正式名がある）---
    Store("からあげ専門店コッコ", "からあげ専ゅ店コッコ", "one"),
    Store("かき氷雪だるま", "かき氷雪だるまや商店", "one"),
    Store("ベビーカステラ工房", "ベビーカステラ本舗", "hard"),
    Store("わたあめとポップコーン", "わたあめとポツプコーン", "two"),
    # --- 不明（マスターに載せない）---
    Store(None, "謎の屋台", "one"),
    Store(None, "飛び込み参加店", "none"),
    Store(None, "未登録ストア", "one"),
    Store(None, "新規出店ABC", "hard"),
]


def _face_slots(kind: str, rng: random.Random) -> List[str]:
    """1 店舗分の画像スロット（種別の並び）を組み立てる。"""
    slots: List[str] = ["food"] * rng.randint(2, 4)
    if kind == "one":
        slots.append("face")
    elif kind == "hard":
        slots.append(rng.choice(["small_face", "offset_face", "busy_face"]))
    elif kind == "two":
        slots.extend(["face", "face2"])
    # kind == "none" は料理写真のみ
    rng.shuffle(slots)
    return slots


def _make_image(slot: str, index: int, rng: random.Random):
    """スロット種別に応じた合成画像を返す。"""
    if slot == "food":
        return synthetic.make_food_image(seed=rng.randint(0, 9999))
    if slot == "face":
        return synthetic.make_face_image(face_scale=1.25, seed=index)
    if slot == "face2":
        return synthetic.make_face_image(face_scale=1.15, seed=index + 500)
    if slot == "small_face":
        return synthetic.make_face_image(face_scale=0.55, seed=index)
    if slot == "offset_face":
        return synthetic.make_face_image(
            face_scale=1.1, center=(0.25, 0.35), seed=index
        )
    return synthetic.make_face_image(face_scale=1.2, bg_noise=45.0, seed=index)


def _write_master(out_dir: Path) -> int:
    """店舗名マスター（Excel）を書き出し、件数を返す。"""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = MASTER_SHEET
    ws.append(["No", "店舗名", "備考"])

    count = 0
    for store in STORES:
        if store.master is None:
            continue  # 不明ケースはマスターに載せない
        count += 1
        ws.append([count, store.master, None])

    wb.save(out_dir / MASTER_FILENAME)
    return count


def generate(out_dir: Path, seed: int = 42) -> None:
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)

    total_images = 0
    for i, store in enumerate(STORES):
        for idx, slot in enumerate(_face_slots(store.faces, rng), start=1):
            ext = ".png" if idx == 4 else ".jpg"
            path = out_dir / f"{store.filename}_{idx:02d}{ext}"
            _make_image(slot, i, rng).save(path, quality=92)
            total_images += 1

    master_count = _write_master(out_dir)

    ambiguous = sum(
        1 for s in STORES if s.master is not None and s.master != s.filename
    )
    unknown = sum(1 for s in STORES if s.master is None)

    print(f"サンプルデータを生成しました: {out_dir}")
    print(f"  マスター: {MASTER_FILENAME}（{master_count} 件）")
    print(f"  画像: {total_images} 枚 / {len(STORES)} 店舗（振り分け前の平置き）")
    print(f"  store-sorter: 確定 {len(STORES) - ambiguous - unknown} ／ "
          f"曖昧 {ambiguous} ／ 不明 {unknown}")
    print("  ※ store-sorter で振り分けると face-picker の入力になります")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="store-sorter / face-picker 共通のサンプルデータを生成する"
    )
    parser.add_argument(
        "--out",
        default="sample_data",
        help="出力先フォルダ（既定: sample_data）",
    )
    parser.add_argument("--seed", type=int, default=42, help="乱数シード")
    parser.add_argument(
        "--clean",
        action="store_true",
        help="出力先を空にしてから生成する（振り分け済みフォルダも消える）",
    )
    args = parser.parse_args()

    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = TOOLS_DIR / out_dir

    if args.clean and out_dir.exists():
        shutil.rmtree(out_dir)

    generate(out_dir, seed=args.seed)


if __name__ == "__main__":
    main()
