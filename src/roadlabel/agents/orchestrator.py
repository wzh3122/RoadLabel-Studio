from __future__ import annotations

from .annotation_executor import AnnotationExecutor
from .contracts import AnnotationCandidate, AnnotationRequest, PolicyCompileRequest, PolicyProposal, PreflightRequest, PreflightResult, ReviewCandidate, ReviewRequest
from .policy_agent import PolicyAgent
from .preflight_agent import PreflightAgent
from .result_reviewer import ResultReviewer


class AgentOrchestrator:
    """Expose four logical roles backed by one injected model client."""

    def __init__(self, client: object) -> None:
        self._policy = PolicyAgent(client)
        self._preflight = PreflightAgent(client)
        self._annotation = AnnotationExecutor(client)
        self._review = ResultReviewer(client)

    async def compile_policy(self, req: PolicyCompileRequest) -> PolicyProposal:
        return await self._policy.compile(req)

    async def preflight(self, req: PreflightRequest) -> PreflightResult:
        return await self._preflight.run(req)

    async def annotate(self, req: AnnotationRequest) -> AnnotationCandidate:
        return await self._annotation.execute(req)

    async def review(self, req: ReviewRequest) -> ReviewCandidate:
        return await self._review.review(req)
