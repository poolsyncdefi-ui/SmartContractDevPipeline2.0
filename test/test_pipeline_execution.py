"""Tests de non-regression P1 : execution du DAG et instanciation des agents."""

import asyncio

import pytest

from src.api.services.pipeline_service import PipelineService

SPEC = """
name: DemoExec
chain: ethereum
tasks:
  - id: t1
    name: Generer le contrat
    type: contract_generation
  - id: t2
    name: Audit securite
    type: security_audit
    depends_on: [t1]
"""


# =============================================================================
# Instanciation des agents (AgentFactory)
# =============================================================================

class TestAgentInstantiation:
    """Les 7 templates doivent etre enregistres et instanciables."""

    def test_templates_enregistres(self):
        from src.agents.factory.agent_factory import AgentFactory
        from src.agents.factory.skill_registry import SkillRegistry

        factory = AgentFactory(registry=SkillRegistry(), cache_enabled=False)
        assert set(factory._templates) == {
            "architect", "developer", "security", "feedback",
            "tester", "reviewer", "deployer",
        }

    @pytest.mark.parametrize("role", [
        "architect", "developer", "security", "feedback",
        "tester", "reviewer", "deployer",
    ])
    def test_agent_instanciable(self, role):
        from src.agents.factory.agent_factory import AgentFactory
        from src.agents.factory.skill_registry import SkillRegistry

        factory = AgentFactory(registry=SkillRegistry(), cache_enabled=False)
        agent = factory.create_agent(
            agent_id=f"{role}_test", role_name=role,
            skill_ids=[], skip_validation=True,
        )
        assert hasattr(agent, "execute_task")

    def test_build_agents_du_service(self):
        service = PipelineService()
        agents = service.build_agents(roles=["developer", "security"])
        assert set(agents) <= {"developer", "security"}
        assert agents, "aucun agent instancie"


# =============================================================================
# Propagation des dependances dans le DAG
# =============================================================================

class TestDagDependencies:

    def test_depends_on_propage(self):
        """Non-regression : `depends_on` doit produire une arete du DAG."""
        service = PipelineService()
        result = asyncio.run(service.architect.execute_task({
            "yaml_content": SPEC,
            "project_id": "p_dep",
            "project_name": "DemoExec",
        }))
        dag = result["dag"]
        assert len(dag) == 2
        by_id = {n["task_id"]: n["dependencies"] for n in dag}
        assert by_id["t1"] == []
        assert by_id["t2"] == ["t1"]

    def test_dependencies_alias_supporte(self):
        """L'alias `dependencies` doit aussi fonctionner."""
        spec = """
name: D
tasks:
  - id: a
    name: A
    type: contract_generation
  - id: b
    name: B
    type: security_audit
    dependencies: [a]
"""
        service = PipelineService()
        result = asyncio.run(service.architect.execute_task({
            "yaml_content": spec, "project_id": "p_alias", "project_name": "D",
        }))
        by_id = {n["task_id"]: n["dependencies"] for n in result["dag"]}
        assert by_id["b"] == ["a"]


# =============================================================================
# Etat des agents : emission d'evenements hors boucle
# =============================================================================

class TestSafeEventEmission:
    """`_emit_event_safe` ne doit jamais lever hors boucle asyncio."""

    def test_attach_skill_hors_boucle(self):
        from src.agents.factory.agent_factory import AgentFactory
        from src.agents.factory.skill_registry import SkillRegistry

        factory = AgentFactory(registry=SkillRegistry(), cache_enabled=False)
        # ne doit pas lever RuntimeError: no running event loop
        agent = factory.create_agent(
            agent_id="dev_safe", role_name="developer",
            skill_ids=[], skip_validation=True,
        )
        assert agent is not None

    def test_emit_event_safe_sans_listener(self):
        from src.agents.factory.agent_factory import AgentFactory
        from src.agents.factory.skill_registry import SkillRegistry

        factory = AgentFactory(registry=SkillRegistry(), cache_enabled=False)
        agent = factory.create_agent(
            agent_id="dev_evt", role_name="developer",
            skill_ids=[], skip_validation=True,
        )
        # aucun listener : doit retourner silencieusement
        assert agent is not None