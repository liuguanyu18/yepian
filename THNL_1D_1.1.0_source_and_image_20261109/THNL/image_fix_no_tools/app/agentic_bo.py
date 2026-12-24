from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any, Dict, Optional

from modules import (
    AcquisitionPolicyModule,
    Evaluator,
    InitializationModule,
    StopController,
    SurrogateConstructionModule,
)

logger = logging.getLogger(__name__)

# Phase order inside one BO round. The start point of a (possibly resumed) run
# is expressed as (start_round, start_phase) and controlled here, not by the
# individual modules.
ROUND_PHASES = ("surrogate", "acquire", "evaluate")


@dataclass
class AgenticBOConfig:
    max_rounds: int = 30
    min_observations_before_stop: Optional[int] = None


class AgenticBO:
    def __init__(
        self,
        initializer: InitializationModule,
        surrogate_builder: SurrogateConstructionModule,
        acquisition_policy: AcquisitionPolicyModule,
        evaluator: Evaluator,
        stop_controller: StopController,
        config: Optional[AgenticBOConfig] = None,
    ):
        self.config = config or AgenticBOConfig()
        self.initializer = initializer
        self.surrogate_builder = surrogate_builder
        self.acquisition_policy = acquisition_policy
        self.evaluator = evaluator
        self.stop_controller = stop_controller

    def run(
        self,
        context: Optional[Dict[str, Any]] = None,
    ) -> dict:
        context = context if context is not None else {}

        start_round = int(context.get("resume_round") or 0)
        start_phase = str(context.get("resume_phase") or ROUND_PHASES[0])
        if start_phase not in ROUND_PHASES:
            raise ValueError(f"Unknown resume phase: {start_phase!r} (expected one of {ROUND_PHASES})")

        if start_round == 0:
            context["round_index"] = 0
            logger.info("Generating initial proposal")
            self.initializer.initialize(context=context)
            logger.info("Evaluating initial proposal")
            self.evaluator.evaluate(context=context)
            logger.info("Initialization completed with %d observation(s)", self._observation_count(context))
            start_round = 1
            start_phase = ROUND_PHASES[0]

        stop_decision = {"should_stop": False, "reason": "Optimization initialized.", "final_result": {}}

        if start_round > self.config.max_rounds:
            stop_decision = {
                "should_stop": True,
                "reason": f"max_rounds={self.config.max_rounds} already reached; nothing left to run.",
                "final_result": {"observation_count": self._observation_count(context)},
            }
        else:
            for round_index in range(start_round, self.config.max_rounds + 1):
                context["round_index"] = round_index
                # On the first round of a resumed run, skip the phases that were
                # already completed; their outputs are reloaded from files by the
                # downstream phases.
                phases = ROUND_PHASES[ROUND_PHASES.index(start_phase):] if round_index == start_round else ROUND_PHASES
                for phase in phases:
                    if phase == "surrogate":
                        logger.info("BO round %d/%d: updating surrogate", round_index, self.config.max_rounds)
                        self.surrogate_builder.update(context=context)
                    elif phase == "acquire":
                        logger.info("BO round %d/%d: proposing parameters", round_index, self.config.max_rounds)
                        self.acquisition_policy.propose(context=context)
                    else:
                        logger.info("BO round %d/%d: evaluating proposal", round_index, self.config.max_rounds)
                        self.evaluator.evaluate(context=context)

                stop_decision = self.stop_controller.should_stop(round_index, context)
                logger.info(
                    "BO round %d/%d completed with %d observation(s): %s",
                    round_index,
                    self.config.max_rounds,
                    self._observation_count(context),
                    stop_decision.get("reason") or "no stop reason provided",
                )
                if stop_decision.get("should_stop"):
                    # The normal surrogate phase runs before evaluation and thus
                    # describes the preceding indexed round.  Refresh it once more
                    # before completing so belief.md is bound to the final data row.
                    logger.info("BO round %d/%d: updating final surrogate", round_index, self.config.max_rounds)
                    context["final_surrogate_update"] = True
                    try:
                        self.surrogate_builder.update(context=context)
                    finally:
                        context.pop("final_surrogate_update", None)
                    break

        return {
            "stop_decision": stop_decision,
            "context": context,
        }

    @staticmethod
    def _observation_count(context: Dict[str, Any]) -> int:
        return int(context.get("observation_count") or 0)
