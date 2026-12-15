"""
NOVA Master Modules Root Package
═════════════════════════════════
Domain Subpackages:
  - modules.core
  - modules.intelligence
  - modules.planning
  - modules.memory
  - modules.execution
  - modules.agents
  - modules.voice
  - modules.system
  - modules.browser
  - modules.workspace
  - modules.perception
  - modules.integrations
  - modules.services
  - modules.security

Maintains 100% backwards compatibility for legacy root imports:
`from modules.nova_master_planner import ...` -> automatically resolves to `modules.planning.nova_master_planner`
"""
import sys
import importlib

# Domain Mapping Registry
_MODULE_MAP = {
    "action_engine": "modules.core.action_engine",
    "agent": "modules.core.agent",
    "agent_registry": "modules.core.agent_registry",
    "contracts": "modules.core.contracts",
    "nova_conversation_engine": "modules.core.nova_conversation_engine",
    "nova_engine": "modules.core.nova_engine",
    "nova_intent_simulator": "modules.core.nova_intent_simulator",
    "nova_router": "modules.core.nova_router",
    "brain": "modules.intelligence.brain",
    "model_router": "modules.intelligence.model_router",
    "intelligence": "modules.intelligence.intelligence",
    "nova_master_planner": "modules.planning.nova_master_planner",
    "nova_goal_planner": "modules.planning.nova_goal_planner",
    "nova_planner": "modules.planning.nova_planner",
    "nova_predictive_planner": "modules.planning.nova_predictive_planner",
    "nova_goal_arbitrator": "modules.planning.nova_goal_arbitrator",
    "nova_cognitive_loop": "modules.planning.nova_cognitive_loop",
    "task_planner": "modules.planning.task_planner",
    "memory": "modules.memory.memory",
    "memory_agent": "modules.memory.memory_agent",
    "nova_context_assembler": "modules.memory.nova_context_assembler",
    "nova_context_engine": "modules.memory.nova_context_engine",
    "nova_entity_graph": "modules.memory.nova_entity_graph",
    "nova_project_memory": "modules.memory.nova_project_memory",
    "nova_referent_resolver": "modules.memory.nova_referent_resolver",
    "nova_strategy_memory": "modules.memory.nova_strategy_memory",
    "nova_world_state": "modules.memory.nova_world_state",
    "profile": "modules.memory.profile",
    "user_memory": "modules.memory.user_memory",
    "nova_multitask_engine": "modules.execution.nova_multitask_engine",
    "nova_orchestrator": "modules.execution.nova_orchestrator",
    "nova_resume": "modules.execution.nova_resume",
    "nova_self_healing": "modules.execution.nova_self_healing",
    "nova_task_resume_engine": "modules.execution.nova_task_resume_engine",
    "nova_task_scheduler": "modules.execution.nova_task_scheduler",
    "hinglish_speech": "modules.voice.hinglish_speech",
    "local_voice": "modules.voice.local_voice",
    "nova_voice_manager": "modules.voice.nova_voice_manager",
    "voice_engine": "modules.voice.voice_engine",
    "wake_engine": "modules.voice.wake_engine",
    "windows_voice_controls": "modules.voice.windows_voice_controls",
    "network_agent": "modules.system.network_agent",
    "nova_system_health": "modules.system.nova_system_health",
    "nova_target_resolver": "modules.system.nova_target_resolver",
    "os_agent": "modules.system.os_agent",
    "os_agent_v2": "modules.system.os_agent_v2",
    "os_command_engine": "modules.system.os_command_engine",
    "os_db": "modules.system.os_db",
    "os_system_snapshot": "modules.system.os_system_snapshot",
    "os_tool_registry": "modules.system.os_tool_registry",
    "system_power_agent": "modules.system.system_power_agent",
    "browser_agent": "modules.browser.browser_agent",
    "existing_chrome": "modules.browser.existing_chrome",
    "nova_web_agent": "modules.browser.nova_web_agent",
    "file_sync_manager": "modules.workspace.file_sync_manager",
    "nova_workspace_agent": "modules.workspace.nova_workspace_agent",
    "camera_agent": "modules.perception.camera_agent",
    "screen_agent": "modules.perception.screen_agent",
    "screen_awareness": "modules.perception.screen_awareness",
    "vision_agent": "modules.perception.vision_agent",
    "agentsource_adapter": "modules.integrations.agentsource_adapter",
    "communication_agent": "modules.integrations.communication_agent",
    "desktop_plugins": "modules.integrations.desktop_plugins",
    "whatsapp_agent": "modules.integrations.whatsapp_agent",
    "automation": "modules.services.automation",
    "experience_engine": "modules.services.experience_engine",
    "proactive_monitor": "modules.services.proactive_monitor",
    "project_followup": "modules.services.project_followup",
    "realtime_sync": "modules.services.realtime_sync",
    "secure_vault": "modules.security.secure_vault",
    "coder_agent": "modules.agents.coder_agent",
}

def __getattr__(name: str):
    """Dynamically resolve legacy un-namespaced module accesses."""
    if name in _MODULE_MAP:
        target_path = _MODULE_MAP[name]
        mod = importlib.import_module(target_path)
        sys.modules[f"modules.{name}"] = mod
        return mod
    raise AttributeError(f"module 'modules' has no attribute '{name}'")

__all__ = [
    "core", "intelligence", "planning", "memory", "execution",
    "agents", "voice", "system", "browser", "workspace",
    "perception", "integrations", "services", "security"
]
