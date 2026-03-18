# 自動配車プロトタイプ（実行に必要な最小構成）

このドキュメントは、**現在の実装（dispatch_engine.py）を動かすために必要なものだけ**をまとめる。
診断・開発・準備用のスクリプトやログ類は対象外。

---

## 1. 何をするエンジンか

`request_excel.csv` のうち **`status=未決定`** の依頼に対して、
ドライバー×車両を探索して割り当て、結果を **`request_excel.csv` に上書き保存**する。

ステータスの扱い（現行実装）:

- `未決定`: 配車対象（通常モード）
- `自社配車計画済み`: 既に予定として確定している扱い（重複チェックでブロック）
- `外部配車決定済み`: 現行実装では重複チェック対象に含めていない（参考情報として保持可能）
- `他社配送分`: 自社対応しない扱い（重複チェック対象外）

補足（重要）:

- 重複チェックで既存予定として扱うのは、現行実装では `自社配車計画済み` のみ
- `dep` または `dest` がサービス圏外の依頼は、自動で `他社配送分` に更新される

補足: `--planned-only` を付けると、`自社配車計画済み` の行だけを「再配車の対象」にできる。
（既存の `未決定` 行は触らない）

---

## 2. 必要ファイル（これだけあれば実行できる）

### 2.1 Pythonスクリプト

- `dispatch_engine.py`（配車エンジン本体）
- `google_routes.py`（移動時間を Google Routes API から取得するための薄いラッパ）

### 2.2 入力CSV（必須）

- `request_excel.csv`（配車対象の台帳。エンジンが上書き更新する）
- `driver_master.csv`（ドライバーマスタ）
- `vehicle_master.csv`（車両マスタ）
- `resource_calendar.csv`（有給/整備/研修/その他のブロック予定）
- `work_time_definition.csv`（基本積込/基本荷卸/付帯作業の標準時間）

### 2.3 入力CSV（任意）

- `travel_matrix.csv`
	- 現在のリポジトリには同梱していない（任意ファイル）
	- Google Routes API が使えない場合のフォールバック用（地点間の `duration_min`）
	- 無い場合でも実行はできるが、移動時間が解決できない依頼は未配車になり得る

### 2.4 設定（任意）

- `.env`
	- `GOOGLE_MAPS_API_KEY` を設定すると Routes API で移動時間を計算する
	- OSの環境変数 `GOOGLE_MAPS_API_KEY` が既にある場合は `.env` は不要

---

## 3. 依頼CSV（request_excel.csv）の必要カラム

エンジンが参照する主なカラム（dtypeは文字列想定）:

- `request_id`（一意キー）
- `date`（`YYYY-MM-DD`）
- `status`（`未決定` / `自社配車計画済み` / `外部配車決定済み` / `他社配送分`）
- `dep`（出発地住所文字列）
- `dest`（目的地住所文字列）
- `desired_time`（`HH:MM`：積込希望時刻）
- `weight_kg`（重量。数値文字列）
- `aux_work`（付帯作業名。`なし` または `work_time_definition.csv` の作業項目に一致する文字列）

エンジンが書き込む（無ければ空列として追加する）カラム:

- `driver_id`
- `vehicle_id`
- `start_time`（`HH:MM`：出庫）
- `end_time`（`HH:MM`：帰庫）

---

## 4. マスタCSVの必要カラム

### 4.1 driver_master.csv

- `driver_id`
- `licenses`（例: `大型,4t,2t` のようなカンマ区切り）
- `skills`（例: `棚入れ,開梱` のようなカンマ区切り）
- `weight_limit_kg`（任意。設定があれば依頼の重量上限制約になる）

曜日別稼働枠（必須）:

- `mon_start`, `mon_end`
- `tue_start`, `tue_end`
- `wed_start`, `wed_end`
- `thu_start`, `thu_end`
- `fri_start`, `fri_end`
- `sat_start`, `sat_end`
- `sun_start`, `sun_end`

いずれかの曜日で枠が空だと、その曜日は稼働不可として扱われる。

### 4.2 vehicle_master.csv

- `vehicle_id`
- `capacity_kg`（最大積載）
- `type`（免許種別判定に使う。`2t` / `4t` / `大型` 等を含む文字列）

### 4.3 resource_calendar.csv

- `date`
- `target_id`（driver_id または vehicle_id）
- `category`
- `start_time`（空なら `00:00` 扱い）
- `end_time`（空なら `23:59` 扱い）

配車可否に影響する `category`（現行実装のブロック対象）:

- `有給`
- `整備`
- `研修`
- `その他`

### 4.4 work_time_definition.csv

- `作業項目`
- `標準時間_分`

少なくとも以下がある想定:

- `基本積込`
- `基本荷卸`
- `棚入れ` / `ラベル貼り` / `開梱` など（requestの `aux_work` と一致する名称）

---

## 5. 配車時刻の計算（現行実装）

移動時間（分）を以下3つ解決する:

- 拠点 → dep
- dep → dest
- dest → 拠点

作業時間（分）:

- `基本積込` + `基本荷卸` + `aux_work`（`なし` 以外なら該当作業の標準時間）

時刻計算:

- `start_time` = `desired_time` - (拠点→dep)
- `end_time` = `desired_time` + 作業時間 + (dep→dest) + (dest→拠点)

※ 候補探索は「出庫〜帰庫がドライバーの稼働枠内に収まる」ことを必須条件にする。

---

## 6. 実行方法

### 6.1 通常実行（未決定を配車）

`system` ディレクトリで:

```bash
python dispatch_engine.py
```

### 6.2 planned-only（自社配車計画済みだけ再配車）

```bash
python dispatch_engine.py --planned-only
```

---

## 7. 出力

- `request_excel.csv` を上書き更新する
- 配車できない場合は標準出力に `[未配車] REQ_xxx: 理由` を出す
- 条件により `status` を `他社配送分` へ更新する（圏外、または自社制約で配車不可の一部ケース）

