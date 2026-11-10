from uuid import uuid4
"""Unified task creation and editing retain legacy identities and recurrence."""
import unittest
from datetime import date
from unittest.mock import patch
from PySide6.QtCore import Qt
from tests import test_project_task_interactions as fixture
from tests.support import evidence_root
from selfManger.action_center import ActionCenter, is_personal_action
from selfManger.ui.task_dialog import UnifiedTaskDialog
from selfManger.ui.action_page import ItemEditor, ItemDialog
from selfManger.ui.theme import setup_theme, apply_theme
from selfManger.storage import Store


class UnifiedProjectTaskTests(unittest.TestCase):
    setUpClass = classmethod(fixture.ProjectTaskInteractionTests.setUpClass.__func__)
    setUp = fixture.ProjectTaskInteractionTests.setUp
    make_window = fixture.ProjectTaskInteractionTests.make_window
    until_idle = fixture.ProjectTaskInteractionTests.until_idle
    settle = fixture.ProjectTaskInteractionTests.settle
    close_window = fixture.ProjectTaskInteractionTests.close_window
    seed = fixture.ProjectTaskInteractionTests.seed
    select_task = fixture.ProjectTaskInteractionTests.select_task

    def test_task_completion_groups_and_status_moves(self):
        setup_theme(self.app)
        window, page, workspace, project = self.seed()
        page.documents.setCurrentWidget(page.task_page)
        listing = page.task_lists['tasks']

        def contents():
            return [listing.item(i).data(Qt.ItemDataRole.UserRole) or listing.item(i).text()
                    for i in range(listing.count())]

        self.assertEqual(contents(), ['未完成（0）', '暂无未完成任务', '已完成（0）', '暂无已完成任务'])
        scope = {'project_id': project, 'project_root': str(workspace.root)}
        tasks = [window.store.add_planned_task({**scope, 'title': title, 'status': status})
                 for title, status in [('准备验收资料', 'planned'), ('推进核心流程', 'active'), ('完成初版设计', 'done')]]
        page.refresh()
        self.settle(window)
        rows = contents()
        self.assertEqual([r for r in rows if isinstance(r, str)], ['未完成（2）', '已完成（1）'])
        split = rows.index('已完成（1）')
        self.assertEqual({r['id'] for r in rows[1:split]}, {tasks[0]['id'], tasks[1]['id']})
        self.assertEqual(rows[-1]['id'], tasks[2]['id'])
        for theme in ('light', 'dark'):
            apply_theme(self.app, theme)
            window.resize(1440, 900)
            self.app.processEvents()
            self.assertTrue(window.grab().save(str(evidence_root() / f'task-groups-{theme}.png')))

        page.set_shared_task_status(self.select_task(page, tasks[1]['id']).data(Qt.ItemDataRole.UserRole), 'done')
        self.settle(window)
        rows = contents()
        self.assertEqual([r for r in rows if isinstance(r, str)], ['未完成（1）', '已完成（2）'])
        self.assertEqual(rows[1]['id'], tasks[0]['id'])
        # Completed rows retain selection, editing, and the ability to return to unfinished.
        done = self.select_task(page, tasks[1]['id']).data(Qt.ItemDataRole.UserRole)
        self.assertTrue(page.task_edit_buttons['tasks'].isEnabled())
        self.assertTrue(page.task_delete_buttons['tasks'].isEnabled())
        page.set_shared_task_status(done, 'active')
        self.settle(window)
        self.assertIn('未完成（2）', contents())
        self.assertIn('已完成（1）', contents())
        for task in tasks[:2]:
            current = self.select_task(page, task['id']).data(Qt.ItemDataRole.UserRole)
            page.set_shared_task_status(current, 'done')
            self.settle(window)
        self.assertEqual(contents()[:3], ['未完成（0）', '暂无未完成任务', '已完成（3）'])

    def test_one_list_creates_and_freely_edits_old_and_new_tasks(self):
        setup_theme(self.app)
        window, page, workspace, project = self.seed()
        scope = {'project_id': project, 'project_root': str(workspace.root)}
        old = window.store.add_planned_task({**scope, 'title': '历史规划任务', 'source': 'ai'}, source_ref="project-doc:fixture:" + uuid4().hex)
        manual = window.store.add_planned_task({**scope, 'title': '历史手工任务'}, 'project-doc:old')
        personal = ActionCenter(window.store).save_action({**scope, 'title': '已关联行动'})
        page.refresh()
        self.settle(window)
        self.assertEqual(list(page.task_lists), ['tasks'])
        self.assertEqual(page.task_lists['tasks'].count(), 6)  # Two headings and the empty completed group.
        page.documents.setCurrentWidget(page.task_page)
        def create(dialog):
            self.assertFalse(hasattr(dialog, 'source'))
            self.assertTrue(dialog.status.isEnabled())
            dialog.title.setText('自由创建的新任务')
            dialog.status.setCurrentIndex(dialog.status.findData('done'))
            dialog.confirm()
            self.settle(window)
            self.assertEqual(dialog.result(), 1)
            return dialog.result()
        with patch.object(UnifiedTaskDialog, 'exec', create):
            page.task_add_buttons['tasks'].click()
        created = next(t for t in page.linked_project_tasks(page.selected()) if t['title'] == '自由创建的新任务')
        self.assertFalse(is_personal_action(created))
        self.assertEqual(created['status'], 'done')
        self.select_task(page, old['id'])
        def edit(dialog):
            self.assertTrue(dialog.status.isEnabled())
            dialog.title.setText('历史任务也能自由编辑')
            dialog.status.setCurrentIndex(dialog.status.findData('done'))
            dialog.notes.setPlainText('用户直接修改完成状态')
            dialog.confirm()
            self.settle(window)
            self.assertEqual(dialog.result(), 1)
            return dialog.result()
        with patch.object(UnifiedTaskDialog, 'exec', edit):
            page.task_edit_buttons['tasks'].click()
        self.assertEqual(window.store.planned_task(old['id'])['status'], 'done')
        self.assertEqual(window.store.planned_task(old['id'])['title'], '历史任务也能自由编辑')
        self.assertEqual(window.store.planned_task(old['id'])['source'], 'manual')
        self.assertEqual(window.store.planned_task(manual['id'])['title'], '历史手工任务')
        self.assertEqual(window.store.planned_task(personal['id'])['title'], '已关联行动')
        reopened = Store(window.store.root)
        self.assertEqual(reopened.planned_task(created['id'])['status'], 'done')
        self.assertTrue(window.grab().save(str(evidence_root() / 'unified-project-tasks.png')))

    def test_linked_recurring_task_edits_here_without_losing_repeat_rule(self):
        window, page, workspace, project = self.seed()
        center = ActionCenter(window.store)
        row = center.save_action({'title': '每天整理项目', 'project_id': project,
            'project_root': str(workspace.root), 'due_date': date.today().isoformat(), 'repeat': 'daily'})
        before = center.rules()[row['id']]
        failures = []
        original_save = window.planning_page.service.save_action
        def tracked_save(*args, **kwargs):
            try:
                return original_save(*args, **kwargs)
            except Exception as exc:
                failures.append(str(exc))
                raise
        page.refresh()
        self.settle(window)
        self.select_task(page, row['id'])
        def edit(dialog):
            editor = dialog.findChild(ItemEditor)
            editor.title.setText('每天检查项目资料')
            editor.save.click()
            self.settle(window)
            self.assertEqual(dialog.result(), 1, str(failures))
            return dialog.result()
        with patch.object(window.planning_page.service, 'save_action', tracked_save), patch.object(ItemDialog, 'exec', edit):
            page.edit_shared_task()
        self.assertEqual(window.store.planned_task(row['id'])['title'], '每天检查项目资料')
        self.assertEqual(center.rules()[row['id']], before)
        self.assertEqual(window.navigation.currentRow(), window.PROJECT)

    def test_schema10_records_are_converted_once_without_losing_content(self):
        window, page, workspace, project = self.seed()
        scope = {'project_id': project, 'project_root': str(workspace.root)}
        old = window.store.add_planned_task({**scope, 'title': '待迁移的旧规划', 'status': 'active',
            'due_date': '2026-11-20', 'notes': '保留原备注'})
        personal = ActionCenter(window.store).save_action({**scope, 'title': '保留个人行动'})
        with window.store.connect() as db:
            db.execute("UPDATE planned_tasks SET source='ai',completion_note='已有完成记录' WHERE id=?", (old['id'],))
            db.execute('PRAGMA user_version=10')
        migrated = Store(window.store.root)
        row = migrated.planned_task(old['id'])
        self.assertEqual(row['source'], 'manual')
        self.assertFalse(is_personal_action(row))
        self.assertEqual((row['title'], row['status'], row['due_date'], row['notes'], row['completion_note']),
            ('待迁移的旧规划', 'active', '2026-11-20', '保留原备注', '已有完成记录'))
        self.assertTrue(is_personal_action(migrated.planned_task(personal['id'])))
        self.assertEqual(Store(window.store.root).planned_task(old['id']), row)
        with migrated.connect() as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 11)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM planned_tasks WHERE source='ai'").fetchone()[0], 0)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        center = ActionCenter(migrated)
        center.save_project_task({**row, 'title': '转换后可编辑', 'status': 'done'}, old['id'], expected=row)
        self.assertEqual(migrated.planned_task(old['id'])['status'], 'done')
