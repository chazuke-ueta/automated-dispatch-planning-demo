from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd

from google_routes import RouteError, get_api_key, get_duration_min


BASE_LOCATION = "三重県鈴鹿市寺家3丁目4-1"
UNDECIDED = "未決定"
PLANNED = "自社配車計画済み"
OUTSOURCED = "他社配送分"
EXTERNAL_PLANNED = "外部配車決定済み"
SCHEDULED_STATUSES = {PLANNED}

WEEKDAY_PREFIX = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
BLOCKING_CALENDAR_CATEGORIES = {"有給", "整備", "研修", "その他"}


@dataclass
class Assignment:
    request_id: str
    date: str
    driver_id: str
    vehicle_id: str
    start: datetime
    end: datetime


def parse_time(date_str: str, time_str: str) -> datetime:
    return datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")


def normalize_str(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip()


def normalize_list(value: object) -> List[str]:
    text = normalize_str(value)
    if not text:
        return []
    return [item.strip() for item in text.split(",") if item.strip()]


def vehicle_license_key(vehicle_type: str) -> str:
    t = normalize_str(vehicle_type)
    if "大型" in t or "10t" in t or "8t" in t or "6t" in t:
        return "大型"
    if "4t" in t:
        return "4t"
    if "2t" in t:
        return "2t"
    return t


def parse_float(value: object) -> Optional[float]:
    text = normalize_str(value)
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def build_travel_minutes(travel_df: pd.DataFrame) -> Dict[Tuple[str, str], int]:
    travel = {}
    for _, row in travel_df.iterrows():
        origin = normalize_str(row.get("origin"))
        dest = normalize_str(row.get("destination"))
        duration = parse_float(row.get("duration_min"))
        if not origin or not dest or duration is None:
            continue
        travel[(origin, dest)] = int(duration)
    return travel


def get_travel_minutes(travel: Dict[Tuple[str, str], int], origin: str, dest: str) -> Optional[int]:
    if (origin, dest) in travel:
        return travel[(origin, dest)]
    if (dest, origin) in travel:
        return travel[(dest, origin)]
    return None


def resolve_travel_minutes(
    travel_fallback: Dict[Tuple[str, str], int],
    origin: str,
    dest: str,
) -> Optional[int]:
    """Resolve duration minutes.

    Prototype policy:
    - Prefer Google Routes API when `GOOGLE_MAPS_API_KEY` is available.
    - Fallback to `travel_matrix.csv` only when API is unavailable or fails.
    """

    if get_api_key():
        try:
            return int(get_duration_min(origin, dest))
        except RouteError as e:
            if not getattr(resolve_travel_minutes, "_warned", False):
                print(f"[WARN] Routes API 呼び出し失敗: {e}")
                setattr(resolve_travel_minutes, "_warned", True)
        except Exception as e:
            if not getattr(resolve_travel_minutes, "_warned", False):
                print(f"[WARN] Routes API 予期せぬ失敗: {type(e).__name__}: {e}")
                setattr(resolve_travel_minutes, "_warned", True)

    return get_travel_minutes(travel_fallback, origin, dest)


def is_chukyo_destination(dest: str) -> bool:
    text = normalize_str(dest)
    if not text:
        return False
    allowed_keywords = [
        "三重", "愛知", "岐阜", "滋賀",
        "鈴鹿", "四日市", "亀山", "津", "松阪", "伊勢", "桑名", "名古屋", "豊田", "甲賀",
    ]
    return any(keyword in text for keyword in allowed_keywords)


def is_in_service_area(address: str) -> bool:
    """Prototype service area check.

    Current policy: treat addresses that look like Chukyo area as in-scope.
    """

    return is_chukyo_destination(address)


def interval_overlap(start1: datetime, end1: datetime, start2: datetime, end2: datetime) -> bool:
    return max(start1, start2) < min(end1, end2)


def load_base_work_times(work_time_df: pd.DataFrame) -> Tuple[int, int, Dict[str, int]]:
    mapping = {}
    for _, row in work_time_df.iterrows():
        key = normalize_str(row.get("作業項目"))
        value = parse_float(row.get("標準時間_分"))
        if key and value is not None:
            mapping[key] = int(value)
    base_load = mapping.get("基本積込", 0)
    base_unload = mapping.get("基本荷卸", 0)
    return base_load, base_unload, mapping


def time_window_for_driver(driver_row: pd.Series, date_str: str) -> Tuple[Optional[datetime], Optional[datetime]]:
    weekday = datetime.strptime(date_str, "%Y-%m-%d").weekday()
    prefix = WEEKDAY_PREFIX[weekday]
    start_col = f"{prefix}_start"
    end_col = f"{prefix}_end"
    start_txt = normalize_str(driver_row.get(start_col))
    end_txt = normalize_str(driver_row.get(end_col))
    if not start_txt or not end_txt:
        return None, None
    return parse_time(date_str, start_txt), parse_time(date_str, end_txt)


def current_daily_minutes(assignments: List[Assignment], driver_id: str, date_str: str) -> int:
    total = 0
    for a in assignments:
        if a.driver_id == driver_id and a.date == date_str:
            total += int((a.end - a.start).total_seconds() // 60)
    return total


def load_existing_assignments(request_df: pd.DataFrame) -> List[Assignment]:
    assignments = []
    rows = request_df[request_df["status"].isin(SCHEDULED_STATUSES)]
    for _, row in rows.iterrows():
        date_str = normalize_str(row.get("date"))
        start_txt = normalize_str(row.get("start_time"))
        end_txt = normalize_str(row.get("end_time"))
        driver_id = normalize_str(row.get("driver_id"))
        vehicle_id = normalize_str(row.get("vehicle_id"))
        request_id = normalize_str(row.get("request_id"))
        if not (date_str and start_txt and end_txt and driver_id and vehicle_id and request_id):
            continue
        try:
            assignments.append(
                Assignment(
                    request_id=request_id,
                    date=date_str,
                    driver_id=driver_id,
                    vehicle_id=vehicle_id,
                    start=parse_time(date_str, start_txt),
                    end=parse_time(date_str, end_txt),
                )
            )
        except ValueError:
            continue
    return assignments


def is_blocked_by_calendar(
    calendar_df: pd.DataFrame,
    date_str: str,
    target_id: str,
    start: datetime,
    end: datetime,
) -> bool:
    rows = calendar_df[
        (calendar_df["date"].astype(str) == date_str)
        & (calendar_df["target_id"].astype(str) == target_id)
        & (calendar_df["category"].isin(BLOCKING_CALENDAR_CATEGORIES))
    ]
    for _, row in rows.iterrows():
        s = normalize_str(row.get("start_time")) or "00:00"
        e = normalize_str(row.get("end_time")) or "23:59"
        try:
            block_start = parse_time(date_str, s)
            block_end = parse_time(date_str, e)
        except ValueError:
            return True
        if interval_overlap(start, end, block_start, block_end):
            return True
    return False


def overlaps_existing(assignments: List[Assignment], date_str: str, driver_id: str, vehicle_id: str, start: datetime, end: datetime) -> bool:
    for a in assignments:
        if a.date != date_str:
            continue
        if a.driver_id == driver_id or a.vehicle_id == vehicle_id:
            if interval_overlap(start, end, a.start, a.end):
                return True
    return False


def reason_label(reason_key: str) -> str:
    mapping = {
        "capacity": "車両不足",
        "license": "免許不一致",
        "calendar": "カレンダー不可",
        "work_hours": "稼働枠外（出庫〜帰庫が勤務時間に収まらない）",
        "overlap": "重複",
        "travel": "移動時間マスタ不足",
        "routes_api": "Routes API失敗",
        "driver_weight": "ドライバー重量制限",
        "input": "入力不備",
    }
    return mapping.get(reason_key, "制約不一致")


def clear_assignment_fields(request_df: pd.DataFrame, idx: int) -> None:
    request_df.at[idx, "driver_id"] = ""
    request_df.at[idx, "vehicle_id"] = ""
    request_df.at[idx, "start_time"] = ""
    request_df.at[idx, "end_time"] = ""


def run_dispatch(base_dir: Path, planned_only: bool = False) -> None:
    request_path = base_dir / "request_excel.csv"
    driver_path = base_dir / "driver_master.csv"
    vehicle_path = base_dir / "vehicle_master.csv"
    calendar_path = base_dir / "resource_calendar.csv"
    travel_path = base_dir / "travel_matrix.csv"
    work_time_path = base_dir / "work_time_definition.csv"

    request_df = pd.read_csv(request_path, dtype=str).fillna("")
    driver_df = pd.read_csv(driver_path, dtype=str).fillna("")
    vehicle_df = pd.read_csv(vehicle_path, dtype=str).fillna("")
    calendar_df = pd.read_csv(calendar_path, dtype=str).fillna("")
    if travel_path.exists():
        travel_df = pd.read_csv(travel_path, dtype=str).fillna("")
    else:
        travel_df = pd.DataFrame(columns=["origin", "destination", "duration_min"])
    work_time_df = pd.read_csv(work_time_path, dtype=str).fillna("")

    required_cols = ["driver_id", "vehicle_id", "start_time", "end_time"]
    for col in required_cols:
        if col not in request_df.columns:
            request_df[col] = ""

    travel_minutes_fallback = build_travel_minutes(travel_df)
    base_load, base_unload, aux_time_map = load_base_work_times(work_time_df)

    drivers = {normalize_str(r["driver_id"]): r for _, r in driver_df.iterrows()}
    vehicles = {normalize_str(r["vehicle_id"]): r for _, r in vehicle_df.iterrows()}

    if planned_only:
        target_idx = request_df.index[request_df["status"] == PLANNED].tolist()
        for idx in target_idx:
            request_df.at[idx, "status"] = UNDECIDED
            clear_assignment_fields(request_df, idx)

        # planned-only mode must not touch rows that were originally undecided.
        undecided_idx = target_idx
    else:
        undecided_idx = request_df.index[request_df["status"] == UNDECIDED].tolist()

    assignments = load_existing_assignments(request_df)

    for idx in undecided_idx:
        req = request_df.loc[idx]
        request_id = normalize_str(req.get("request_id"))
        date_str = normalize_str(req.get("date"))
        dep = normalize_str(req.get("dep"))
        dest = normalize_str(req.get("dest"))
        desired_time = normalize_str(req.get("desired_time"))
        aux_work = normalize_str(req.get("aux_work"))
        weight = parse_float(req.get("weight_kg")) or 0.0

        if not dep or not dest:
            print(f"[未配車] {request_id}: {reason_label('input')}（dep/dest不足）")
            continue

        # 長距離/対象外は dep/dest のどちらかが圏外なら外部委託へ。
        if not (is_in_service_area(dep) and is_in_service_area(dest)):
            request_df.at[idx, "status"] = OUTSOURCED
            clear_assignment_fields(request_df, idx)
            continue

        if not date_str or not desired_time:
            print(f"[未配車] {request_id}: {reason_label('input')}（date/desired_time不足）")
            continue

        to_dep = resolve_travel_minutes(travel_minutes_fallback, BASE_LOCATION, dep)
        dep_to_dest = resolve_travel_minutes(travel_minutes_fallback, dep, dest)
        dest_to_base = resolve_travel_minutes(travel_minutes_fallback, dest, BASE_LOCATION)
        if to_dep is None or dep_to_dest is None or dest_to_base is None:
            if get_api_key():
                print(f"[未配車] {request_id}: {reason_label('routes_api')}")
            else:
                print(f"[未配車] {request_id}: {reason_label('travel')}")
            continue

        try:
            desired_dt = parse_time(date_str, desired_time)
        except ValueError:
            print(f"[未配車] {request_id}: {reason_label('input')}（desired_time形式不正）")
            continue

        aux_minutes = 0
        if aux_work and aux_work != "なし":
            aux_minutes = aux_time_map.get(aux_work, 0)
        total_work = base_load + base_unload + aux_minutes

        start_dt = desired_dt - timedelta(minutes=to_dep)
        end_dt = desired_dt + timedelta(minutes=(total_work + dep_to_dest + dest_to_base))

        candidates = []
        failure_reasons = Counter()

        for driver_id, driver in drivers.items():
            driver_window_start, driver_window_end = time_window_for_driver(driver, date_str)
            if driver_window_start is None or driver_window_end is None:
                failure_reasons["work_hours"] += 1
                continue

            driver_weight_limit = parse_float(driver.get("weight_limit_kg"))
            if driver_weight_limit is not None and weight > driver_weight_limit:
                failure_reasons["driver_weight"] += 1
                continue

            driver_licenses = normalize_list(driver.get("licenses"))
            driver_skills = normalize_list(driver.get("skills"))

            if start_dt < driver_window_start or end_dt > driver_window_end:
                failure_reasons["work_hours"] += 1
                continue

            if is_blocked_by_calendar(calendar_df, date_str, driver_id, start_dt, end_dt):
                failure_reasons["calendar"] += 1
                continue

            for vehicle_id, vehicle in vehicles.items():
                capacity = parse_float(vehicle.get("capacity_kg")) or 0.0
                if weight > capacity:
                    failure_reasons["capacity"] += 1
                    continue

                required_license = vehicle_license_key(vehicle.get("type"))
                if required_license and required_license not in driver_licenses:
                    failure_reasons["license"] += 1
                    continue

                if is_blocked_by_calendar(calendar_df, date_str, vehicle_id, start_dt, end_dt):
                    failure_reasons["calendar"] += 1
                    continue

                if overlaps_existing(assignments, date_str, driver_id, vehicle_id, start_dt, end_dt):
                    failure_reasons["overlap"] += 1
                    continue

                skill_match = 0
                if aux_work and aux_work != "なし" and aux_work in driver_skills:
                    skill_match = 1

                daily_minutes = current_daily_minutes(assignments, driver_id, date_str)
                candidates.append((skill_match, daily_minutes, driver_id, vehicle_id))

        if not candidates:
            if failure_reasons:
                top_reason = failure_reasons.most_common(1)[0][0]
                print(f"[未配車] {request_id}: {reason_label(top_reason)}")
            else:
                print(f"[未配車] {request_id}: 制約不一致")

            # 業務的に自社対応できない場合のみ「他社配送分」へ回す。
            outsource_allowed = {
                "capacity",
                "license",
                "calendar",
                "work_hours",
                "overlap",
                "driver_weight",
            }
            if failure_reasons and top_reason in outsource_allowed:
                request_df.at[idx, "status"] = OUTSOURCED
                clear_assignment_fields(request_df, idx)
            continue

        candidates.sort(key=lambda x: (-x[0], x[1], x[2], x[3]))
        _, _, selected_driver, selected_vehicle = candidates[0]

        request_df.at[idx, "status"] = PLANNED
        request_df.at[idx, "driver_id"] = selected_driver
        request_df.at[idx, "vehicle_id"] = selected_vehicle
        request_df.at[idx, "start_time"] = start_dt.strftime("%H:%M")
        request_df.at[idx, "end_time"] = end_dt.strftime("%H:%M")

        assignments.append(
            Assignment(
                request_id=request_id,
                date=date_str,
                driver_id=selected_driver,
                vehicle_id=selected_vehicle,
                start=start_dt,
                end=end_dt,
            )
        )

    request_df.to_csv(request_path, index=False)
    if planned_only:
        print("request_excel.csv を更新しました。（planned-only mode）")
    else:
        print("request_excel.csv を更新しました。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Prototype dispatch engine")
    parser.add_argument(
        "--planned-only",
        action="store_true",
        help="status=自社配車計画済み のみを再配車対象にする（既存の未決定は触らない）",
    )
    args = parser.parse_args()

    run_dispatch(Path(__file__).resolve().parent, planned_only=args.planned_only)