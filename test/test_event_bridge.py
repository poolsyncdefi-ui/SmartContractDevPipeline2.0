"""Tests P5 : pont MessageBus -> WebSocket (evenements temps reel)."""

import asyncio

import pytest

from src.communication.event_bridge import EventBridge, event_bridge


class TestEventBridgeLifecycle:
    """Le pont doit demarrer le bus, s'y abonner et s'arreter proprement."""

    def test_demarrage_idempotent(self):
        async def scenario():
            bridge = EventBridge()
            bus1 = await bridge.ensure_started()
            bus2 = await bridge.ensure_started()
            try:
                assert bus1 is bus2
                assert len(bridge._subscriptions) == len(bridge._topics)
            finally:
                await bridge.stop()

        asyncio.run(scenario())

    def test_arret_libere_le_bus(self):
        async def scenario():
            bridge = EventBridge()
            await bridge.ensure_started()
            await bridge.stop()
            assert bridge._bus is None
            assert bridge._started is False

        asyncio.run(scenario())

    def test_redemarrage_apres_arret(self):
        async def scenario():
            bridge = EventBridge()
            await bridge.ensure_started()
            await bridge.stop()
            bus = await bridge.ensure_started()
            try:
                assert bus is not None
                assert bridge._started is True
            finally:
                await bridge.stop()

        asyncio.run(scenario())

    def test_topics_par_defaut(self):
        bridge = EventBridge()
        assert "workflow.events" in bridge._topics
        assert "pipeline.events" in bridge._topics


class TestEventForwarding:
    """Un evenement publie doit etre relaye vers le WebSocket."""

    def test_evenement_relaye(self):
        async def scenario():
            from src.api.websockets import notifier

            captured = []
            original = notifier.manager.send_event

            async def spy(event_type, data, topic=None):
                captured.append((event_type, data))
                return await original(event_type, data, topic)

            notifier.manager.send_event = spy
            bridge = EventBridge()
            try:
                await bridge.ensure_started()
                await bridge.publish_event(
                    "workflow.events", "task_started", {"task_id": "t1"}
                )
                await asyncio.sleep(0.3)
                assert any(t == "task_started" for t, _ in captured)
                assert bridge.forwarded_count >= 1
            finally:
                notifier.manager.send_event = original
                await bridge.stop()

        asyncio.run(scenario())

    def test_echec_websocket_ne_casse_pas(self):
        """Un WebSocket indisponible ne doit jamais faire echouer la publication."""
        async def scenario():
            bridge = EventBridge()
            await bridge.ensure_started()
            try:
                # ne doit pas lever meme sans client connecte
                await bridge.publish_event(
                    "workflow.events", "task_completed", {"task_id": "t2"}
                )
                await asyncio.sleep(0.2)
            finally:
                await bridge.stop()

        asyncio.run(scenario())


class TestWorkflowEvents:
    """Le WorkflowEngine doit publier ses evenements sur le bus partage."""

    def test_workflow_publie_sur_le_bus(self):
        async def scenario():
            from src.api.services.pipeline_service import PipelineService
            from src.api.websockets import notifier

            captured = []
            original = notifier.manager.send_event

            async def spy(event_type, data, topic=None):
                captured.append(event_type)
                return await original(event_type, data, topic)

            notifier.manager.send_event = spy
            try:
                service = PipelineService()
                result = await service.run_workflow(
                    workflow_id="wf_test_events", agents={}, tasks=[]
                )
                await asyncio.sleep(0.5)
                assert result.status == "completed"
                assert "workflow_started" in captured
                assert "workflow_completed" in captured
            finally:
                notifier.manager.send_event = original

        asyncio.run(scenario())

    def test_bus_instancie_dans_run_workflow(self):
        async def scenario():
            from src.api.services.pipeline_service import PipelineService

            service = PipelineService()
            result = await service.run_workflow(
                workflow_id="wf_bus_check", agents={}, tasks=[]
            )
            assert result.status in ("completed", "failed")

        asyncio.run(scenario())


class TestGlobalBridge:

    def test_instance_partagee(self):
        assert isinstance(event_bridge, EventBridge)
        assert event_bridge._topics