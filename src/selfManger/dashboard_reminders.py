"""Convert legacy dashboard notices into editable actions once per database."""
from datetime import date, timedelta
from uuid import NAMESPACE_URL, uuid5

from .action_center import ActionCenter
from .domain import UserError


IMPORT_MARKER = "dashboard_reminders_imported_v1"


def review_reminders(center: ActionCenter, day: date) -> list[dict]:
    completed = {item["period_key"] for item in center.reviews()}
    week_end = day - timedelta(days=(day.weekday() + 1) % 7)
    week_start = week_end - timedelta(days=6)
    iso = week_start.isocalendar()
    month_start = day.replace(day=1)
    month_end = (month_start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    if day < month_end:
        month_end = month_start - timedelta(days=1)
    periods = ((f"weekly:{iso.year}-W{iso.week:02d}", "周复盘", week_end),
               (f"monthly:{month_end:%Y-%m}", "月度复盘", month_end))
    return [{"kind": "review", "title": title, "day": end.isoformat(), "period_key": key,
             "detail": title + "待完成"} for key, title, end in periods if key not in completed]


def import_dashboard_reminders(service, context) -> None:
    """Import the current legacy notices, preserving later edits and deletions."""
    if service.store.setting(IMPORT_MARKER, False):
        return
    center = ActionCenter(service.store)
    today = date.today()
    reminders = [{"key": item["period_key"], "title": item["title"] + "待写",
                  "due_date": item["day"], "notes": f"完成截至 {item['day']} 的{item['title']}，可在周月复盘中记录正文。"}
                 for item in review_reminders(center, today)]
    pending = []
    for resource in service.backup_resources():
        context.checkpoint()
        try:
            health = service.backup_health(resource, service.backup_root())
        except (OSError, ValueError, KeyError, TypeError, UserError):
            pending.append(resource.name + "（状态暂不可读，请检查）")
            continue
        if health.get("state") not in {"已校验", "已演练"}:
            pending.append(resource.name)
    if pending:
        reminders.append({"key": "backup-verification", "title": "资料备份校验",
                          "due_date": today.isoformat(),
                          "notes": "前往数据安全检查备份并执行校验：\n" + "\n".join("- " + name for name in pending)})
    context.checkpoint()
    with service.store.atomic():
        if service.store.setting(IMPORT_MARKER, False):
            return
        existing = center.actions("all", day=today)
        for item in reminders:
            identity = uuid5(NAMESPACE_URL, "selfManger:dashboard-reminder:" + item["key"]).hex
            with service.store.connect() as db:
                deleted = db.execute("SELECT 1 FROM planning_deletions WHERE entity_type='action' AND entity_id=?",
                                     (identity,)).fetchone()
            if deleted or service.store.planned_task(identity):
                continue
            if any(row["title"] == item["title"] and row["due_date"] == item["due_date"] for row in existing):
                continue
            center.save_action(item, identity)
        service.store.set_setting(IMPORT_MARKER, True)
