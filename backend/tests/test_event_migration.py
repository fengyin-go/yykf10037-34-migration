"""事件换号迁移端到端测试。

复刻题述场景：甲乙两县各有旧号 1 的事件，合并上线、新调度已开始，一笔存量
记录来源更正迟到。分别核实：
- 旧号兼容回查（来源 + 新号 + 原导入凭据 + 出动记录）；
- 来源不足的存量单保留待核、不并同名灾害，补核后继续办理；
- 切换期确认响应的实际出动只生成一次（旧号、新号不会各出一张）。
"""
from __future__ import annotations

import unittest

from app.services import event_migration as migration
from app.services.orchestrator import on_disaster_event_confirmed
from app.store import store


class EventMigrationTest(unittest.TestCase):
    def setUp(self) -> None:
        # 每个用例都从干净的种子数据开始，避免与其它测试文件共享可变状态。
        store.reset()

    def tearDown(self) -> None:
        store.reset()

    # ---- 公共造数：两县同号事件 + 各一笔旧出动 + 一笔来源不足的迟到记录 ---- #
    def _seed_two_counties_same_legacy_no(self) -> dict:
        # 甲乙两县旧系统都有「1号事件」，且灾害同名，验证不会被并成一个事件。
        ev_a = migration.import_legacy_event({
            "source_county": "甲县", "legacy_event_no": 1,
            "disaster_name": "城区内涝", "disaster_type": "水文灾害",
            "location": "甲县城区", "import_credential": "甲县2026年导入清单第3页",
        })
        ev_b = migration.import_legacy_event({
            "source_county": "乙县", "legacy_event_no": 1,
            "disaster_name": "城区内涝", "disaster_type": "水文灾害",
            "location": "乙县城区", "import_credential": "乙县应急办交接函017号",
        })

        # 两县各一笔确定来源的旧队伍出动。
        dep_a = migration.import_legacy_deploy({
            "source_county": "甲县", "legacy_event_no": 1,
            "队伍名称": "甲县抢险一队", "出动人数": 20,
            "import_credential": "甲县出动凭据-A01", "source_confirmed": True,
        })
        dep_b = migration.import_legacy_deploy({
            "source_county": "乙县", "legacy_event_no": 1,
            "队伍名称": "乙县抢险二队", "出动人数": 15,
            "import_credential": "乙县出动凭据-B07", "source_confirmed": True,
        })

        # 来源更正迟到：导入时来源不足，只能待核，不许猜并。
        dep_late = migration.import_legacy_deploy({
            "source_county": "未知县", "legacy_event_no": 1,
            "队伍名称": "来源待核的旧队伍", "出动人数": 8,
            "import_credential": "残缺凭据-待补", "source_confirmed": False,
        })
        return {"ev_a": ev_a, "ev_b": ev_b,
                "dep_a": dep_a, "dep_b": dep_b, "dep_late": dep_late}

    def test_same_legacy_no_get_distinct_stable_events(self):
        """两县同号事件必须各自办成独立事件，稳定编号不同，不并同名灾害。"""
        data = self._seed_two_counties_same_legacy_no()
        map_a = data["ev_a"]["mapping"]
        map_b = data["ev_b"]["mapping"]

        self.assertNotEqual(map_a["stable_event_no"], map_b["stable_event_no"])
        self.assertNotEqual(map_a["disaster_event_id"], map_b["disaster_event_id"])
        # 稳定编号全局唯一且顺序分配。
        self.assertEqual(map_a["stable_event_no"], "EVT-000001")
        self.assertEqual(map_b["stable_event_no"], "EVT-000002")
        # 同名灾害也没有合并：库里是两条独立灾害记录。
        self.assertIsNotNone(store.find("disaster_event", map_a["disaster_event_id"]))
        self.assertIsNotNone(store.find("disaster_event", map_b["disaster_event_id"]))

    def test_repeated_import_keeps_single_mapping(self):
        """已有对照反复迁移只记一次：重复导入同县同旧号不重复建号建档。"""
        self._seed_two_counties_same_legacy_no()
        mappings_before = len(store.rows(migration.MAPPING_MODULE))
        events_before = len(store.rows("disaster_event"))

        again = migration.import_legacy_event({
            "source_county": "甲县", "legacy_event_no": 1,
            "disaster_name": "城区内涝", "import_credential": "甲县2026年导入清单第3页",
        })
        self.assertFalse(again["created"])
        self.assertEqual(again["mapping"]["stable_event_no"], "EVT-000001")
        self.assertEqual(len(store.rows(migration.MAPPING_MODULE)), mappings_before)
        self.assertEqual(len(store.rows("disaster_event")), events_before)

    def test_migrate_confirmed_and_keep_unverified(self):
        """确定来源按对照联迁移，来源不足保留待核且不关联任何事件。"""
        data = self._seed_two_counties_same_legacy_no()
        result = migration.migrate_legacy_records()

        # 两笔确定来源各生成一张调度单，待核一笔被跳过。
        self.assertEqual(result["migrated_deploys"], 2)
        self.assertEqual(len(result["skipped_pending"]), 1)

        late_id = data["dep_late"]["legacy_deploy"]["id"]
        late = store.find(migration.LEGACY_MODULE, late_id)
        self.assertEqual(late["status"], migration.STATUS_PENDING_VERIFY)
        self.assertIsNone(late["disaster_event_id"])  # 绝不并到同名灾害

        # 两张新调度单分别归属两个不同事件，唯一对应。
        deploys = store.rows("team_deploy")
        new_a = [d for d in deploys if d.get("legacy_credential") == "甲县出动凭据-A01"][0]
        new_b = [d for d in deploys if d.get("legacy_credential") == "乙县出动凭据-B07"][0]
        self.assertEqual(new_a["disaster_event_id"],
                         data["ev_a"]["mapping"]["disaster_event_id"])
        self.assertEqual(new_b["disaster_event_id"],
                         data["ev_b"]["mapping"]["disaster_event_id"])
        self.assertNotEqual(new_a["disaster_event_id"], new_b["disaster_event_id"])
        # 新调度单带稳定编号与完整溯源。
        self.assertEqual(new_a["stable_event_no"], "EVT-000001")
        self.assertEqual(new_b["stable_event_no"], "EVT-000002")

    def test_repeat_migration_is_idempotent(self):
        """再试一次重复迁移：已迁移的不重复出单，对照联复用。"""
        self._seed_two_counties_same_legacy_no()
        first = migration.migrate_legacy_records()
        deploys_after_first = len(store.rows("team_deploy"))

        second = migration.migrate_legacy_records()
        self.assertEqual(second["migrated_deploys"], 0)
        self.assertEqual(len(store.rows("team_deploy")), deploys_after_first)
        # 待核那笔依然待核，不会因重复迁移被误处理。
        self.assertEqual(len(second["skipped_pending"]), 1)
        # 对照联仍是两条，没有因为重复迁移新增。
        self.assertEqual(len(store.rows(migration.MAPPING_MODULE)), 2)
        self.assertEqual(first["mappings_used"], 2)

    def test_legacy_lookup_compatible_with_source_and_credentials(self):
        """旧号查询保持兼容：带签发地回查来源、新号、凭据和出动记录。"""
        data = self._seed_two_counties_same_legacy_no()
        migration.migrate_legacy_records()

        lookup_a = migration.lookup_legacy_event("甲县", 1)
        self.assertTrue(lookup_a["ok"])
        self.assertEqual(lookup_a["来源签发地"], "甲县")
        self.assertEqual(lookup_a["stable_event_no"], "EVT-000001")
        self.assertEqual(lookup_a["import_credential"], "甲县2026年导入清单第3页")
        # 回查到甲县自己的历史出动，而不是乙县同号事件的出动。
        self.assertEqual(lookup_a["migrated_count"], 1)
        teams = {d["队伍名称"] for d in lookup_a["legacy_deploys"]}
        self.assertIn("甲县抢险一队", teams)
        self.assertNotIn("乙县抢险二队", teams)

        # 乙县同号旧号 1 必须定位到乙县签发地和另一个稳定编号。
        lookup_b = migration.lookup_legacy_event("乙县", 1)
        self.assertEqual(lookup_b["来源签发地"], "乙县")
        self.assertEqual(lookup_b["stable_event_no"], "EVT-000002")
        self.assertEqual(lookup_b["import_credential"], "乙县应急办交接函017号")

        # 不带正确签发地查不到（重号下不能模糊定位）。
        miss = migration.lookup_legacy_event("丙县", 1)
        self.assertIn("error", miss)

    def test_pending_verify_then_continue(self):
        """来源待核的单补核后继续办理，归属被补核事件，且只生成一张单。"""
        data = self._seed_two_counties_same_legacy_no()
        migration.migrate_legacy_records()
        late_id = data["dep_late"]["legacy_deploy"]["id"]

        # 补核前先确认它仍待核、无归属。
        before = store.find(migration.LEGACY_MODULE, late_id)
        self.assertEqual(before["status"], migration.STATUS_PENDING_VERIFY)

        # 来源更正迟到：确认它其实属于乙县旧号 1。
        result = migration.verify_pending_deploy(
            late_id, "乙县", 1, verify_note="乙县来函补全来源")
        self.assertTrue(result["ok"])
        self.assertEqual(result["stable_event_no"], "EVT-000002")

        after = store.find(migration.LEGACY_MODULE, late_id)
        self.assertEqual(after["status"], migration.STATUS_MIGRATED)
        self.assertEqual(after["disaster_event_id"],
                         data["ev_b"]["mapping"]["disaster_event_id"])

        # 乙县事件现在有两张实际出动（原乙县 + 补核单），甲县仍是一张，互不串号。
        lookup_b = migration.lookup_legacy_event("乙县", 1)
        self.assertEqual(lookup_b["migrated_count"], 2)
        lookup_a = migration.lookup_legacy_event("甲县", 1)
        self.assertEqual(lookup_a["migrated_count"], 1)

        # 补核用的对照联没有新建，仍是原来那两条。
        self.assertEqual(len(store.rows(migration.MAPPING_MODULE)), 2)

    def test_verify_requires_existing_mapping(self):
        """补核指向一个没有对照联的旧号时必须拒绝，记录继续待核。"""
        data = self._seed_two_counties_same_legacy_no()
        late_id = data["dep_late"]["legacy_deploy"]["id"]
        result = migration.verify_pending_deploy(late_id, "丁县", 9)
        self.assertIn("error", result)
        still = store.find(migration.LEGACY_MODULE, late_id)
        self.assertEqual(still["status"], migration.STATUS_PENDING_VERIFY)

    def test_confirm_response_during_switch_generates_single_deploy(self):
        """切换间提交新事件确认：实际出动只生成一次，重复确认不旧号新号各一张。"""
        self._seed_two_counties_same_legacy_no()
        migration.migrate_legacy_records()

        # 切换后新建并确认一个全新灾害（模拟新调度，使用稳定事件体系）。
        created = migration.import_legacy_event({
            "source_county": "丙县", "legacy_event_no": 7,
            "disaster_name": "丙县山洪", "import_credential": "丙县新建事件凭据",
        })
        new_event_id = created["mapping"]["disaster_event_id"]
        deploys_before = len(store.rows("team_deploy"))
        allocs_before = len(store.rows("material_alloc"))

        first = on_disaster_event_confirmed(new_event_id)
        self.assertEqual(first["triggered_deploys"], 1)
        self.assertEqual(first["triggered_allocs"], 1)
        self.assertEqual(len(store.rows("team_deploy")), deploys_before + 1)

        # 切换期再次确认同一事件：幂等，不重复生成调度/调配单。
        second = on_disaster_event_confirmed(new_event_id)
        self.assertEqual(second["triggered_deploys"], 0)
        self.assertEqual(second["triggered_allocs"], 0)
        self.assertTrue(second.get("idempotent"))
        self.assertEqual(len(store.rows("team_deploy")), deploys_before + 1)
        self.assertEqual(len(store.rows("material_alloc")), allocs_before + 1)

        # 该新事件名下实际出动只有一张自动联动单，没有旧号、新号各一张。
        own_deploys = [
            d for d in store.rows("team_deploy")
            if d.get("disaster_event_id") == new_event_id
        ]
        self.assertEqual(len(own_deploys), 1)

    def test_actual_deploys_resolve_to_unique_events(self):
        """队伍调度凭对照联核对出动所属唯一事件，全量出动归属可一一回溯。"""
        data = self._seed_two_counties_same_legacy_no()
        migration.migrate_legacy_records()
        migration.verify_pending_deploy(
            data["dep_late"]["legacy_deploy"]["id"], "甲县", 1,
            verify_note="迟到更正，归属甲县")

        # 每张迁移/补核生成的调度单都唯一指向一个稳定事件。
        tracked = [d for d in store.rows("team_deploy") if "stable_event_no" in d]
        by_event: dict[int, list[str]] = {}
        for d in tracked:
            by_event.setdefault(d["disaster_event_id"], []).append(d["队伍名称"])

        ids = list(by_event)
        self.assertEqual(len(ids), len(set(ids)))  # 归属事件唯一
        # 甲县两笔（原甲县 + 补核），乙县一笔。
        self.assertEqual(
            sorted(by_event[data["ev_a"]["mapping"]["disaster_event_id"]]),
            sorted(["甲县抢险一队", "来源待核的旧队伍"]),
        )
        self.assertEqual(
            by_event[data["ev_b"]["mapping"]["disaster_event_id"]], ["乙县抢险二队"])

    def test_validation_errors(self):
        """缺字段和非法旧号被拒绝。"""
        bad = migration.import_legacy_event({"source_county": "甲县"})
        self.assertIn("error", bad)
        bad_no = migration.import_legacy_event({
            "source_county": "甲县", "legacy_event_no": "x",
            "disaster_name": "n", "import_credential": "c",
        })
        self.assertIn("error", bad_no)
        bad_dep = migration.import_legacy_deploy({"source_county": "甲县"})
        self.assertIn("error", bad_dep)


if __name__ == "__main__":
    unittest.main()
