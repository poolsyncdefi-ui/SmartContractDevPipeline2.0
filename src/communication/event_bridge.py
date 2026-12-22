# ==============================================================================
# Smart Contract Dev Pipeline 2.0 - Event Bridge
# ==============================================================================
# Fichier: src/communication/event_bridge.py
# Description: Pont entre le MessageBus interne et le notifier WebSocket.
#
# Le WorkflowEngine publie ses evenements sur le MessageBus (`workflow.events`),
# mais personne ne les reliait au WebSocket : le dashboard ne voyait donc pas
# la progression du pipeline. Ce module comble ce trou :
#
#     WorkflowEngine --publish--> MessageBus --subscribe--> EventBridge
#                                                          |
#                                                          v
#                                          ConnectionManager.broadcast (WS)
#
# Le bus est partage et demarre paresseusement (`ensure_started`), ce qui
# permet de l'utiliser depuis une `BackgroundTask` FastAPI sans dependre du
# cycle de vie de l'application.
# ==============================================================================

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict, List, Optional

from src.communication.message_bus import MessageBus
from src.communication.message_models import BaseMessage, EventMessage

logger = logging.getLogger(__name__)


class EventBridge:
    """
    Relaie les evenements du MessageBus vers le WebSocket.

    Example:
        >>> bridge = EventBridge()
        >>> bus = await bridge.ensure_started()
        >>> await bridge.publish_event("pipeline.events", "task_started", {"task_id": "t1"})
    """

    #: Topics ecoutes par defaut
    DEFAULT_TOPICS = ("workflow.events", "pipeline.events", "agent.events")

    def __init__(
        self,
        topics: Optional[List[str]] = None,
        bus_name: str = "pipeline_bus",
    ):
        """
        Initialise le pont.

        Args:
            topics: Topics a relayer. Par defaut `DEFAULT_TOPICS`.
            bus_name: Nom du MessageBus partage.
        """
        self._topics = list(topics) if topics else list(self.DEFAULT_TOPICS)
        self._bus_name = bus_name
        self._bus: Optional[MessageBus] = None
        self._subscriptions: List[str] = []
        self._started = False
        self._start_lock = asyncio.Lock()
        self._forwarded = 0

    # -------------------------------------------------------------------------
    # ACCESSEURS
    # -------------------------------------------------------------------------

    @property
    def bus(self) -> Optional[MessageBus]:
        """Bus sous-jacent (None si non demarre)."""
        return self._bus

    @property
    def forwarded_count(self) -> int:
        """Nombre d'evenements relayes vers le WebSocket."""
        return self._forwarded

    # -------------------------------------------------------------------------
    # CYCLE DE VIE
    # -------------------------------------------------------------------------

    async def ensure_started(self) -> MessageBus:
        """
        Demarre le bus et les abonnements si necessaire (idempotent).

        Returns:
            MessageBus: Le bus pret a publier.
        """
        if self._started and self._bus is not None:
            return self._bus

        async with self._start_lock:
            if self._started and self._bus is not None:
                return self._bus

            bus = MessageBus(name=self._bus_name)
            await bus.start()

            for topic in self._topics:
                sub_id = await bus.subscribe(topic, self._handle_message)
                self._subscriptions.append(sub_id)

            self._bus = bus
            self._started = True
            logger.info(
                "EventBridge started (topics=%s)", ", ".join(self._topics)
            )
            return bus

    async def stop(self) -> None:
        """Arrete le bus et libere les abonnements."""
        if not self._started or self._bus is None:
            return

        try:
            for sub_id in self._subscriptions:
                try:
                    await self._bus.unsubscribe(sub_id)
                except Exception:
                    pass
            self._subscriptions.clear()
            await self._bus.stop()
        finally:
            self._bus = None
            self._started = False
            logger.info("EventBridge stopped")

    # -------------------------------------------------------------------------
    # RELAIS DES EVENEMENTS
    # -------------------------------------------------------------------------

    async def _handle_message(self, message: BaseMessage) -> None:
        """
        Callback appele par le MessageBus a chaque message publie.

        Args:
            message: Message recu (attend un `EventMessage`).
        """
        if not isinstance(message, EventMessage):
            return

        payload = message.payload or {}
        event_type = payload.get("event_type") or "message"
        data = payload.get("data") or {}
        workflow_id = payload.get("workflow_id")

        # Enrichit le payload du workflow_id pour que le client sache
        # quel workflow est concerne.
        if workflow_id and isinstance(data, dict) and "workflow_id" not in data:
            data = {**data, "workflow_id": workflow_id}

        await self._forward_to_websocket(event_type, data)

    async def _forward_to_websocket(self, event_type: str, data: Dict[str, Any]) -> None:
        """
        Envoie l'evenement au ConnectionManager (WebSocket).

        Un echec de diffusion (aucun client connecte, boucle fermee) ne doit
        jamais remonter : le pipeline ne doit pas echouer parce que personne
        n'ecoute.

        Args:
            event_type: Nom de l'evenement.
            data: Donnees associees.
        """
        try:
            from src.api.websockets import notifier

            await notifier.manager.send_event(event_type, data)
            self._forwarded += 1
        except Exception as exc:
            logger.debug("WebSocket forward skipped: %s", exc)

    # -------------------------------------------------------------------------
    # PUBLICATION UTILITAIRE
    # -------------------------------------------------------------------------

    async def publish_event(
        self,
        topic: str,
        event_type: str,
        data: Dict[str, Any],
        sender: str = "pipeline",
    ) -> None:
        """
        Publie un evenement sur le bus (et donc vers le WebSocket).

        Args:
            topic: Topic de publication.
            event_type: Nom de l'evenement.
            data: Donnees associees.
            sender: Emetteur.
        """
        bus = await self.ensure_started()
        message = EventMessage(
            sender=sender,
            payload={"event_type": event_type, "data": data},
        )
        await bus.publish(topic, message)


# ==============================================================================
# INSTANCE PARTAGEE
# ==============================================================================

#: Pont global utilise par le pipeline et l'application FastAPI.
event_bridge = EventBridge()


async def get_event_bus() -> MessageBus:
    """Retourne le MessageBus partage (demarre si necessaire)."""
    return await event_bridge.ensure_started()


__all__ = ["EventBridge", "event_bridge", "get_event_bus"]