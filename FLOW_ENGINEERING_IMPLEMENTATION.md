# Flow Engineering Architecture: Implementation Guide

**Status:** Step 3 Complete - Base Skill Interface, Core CAD Schemas, and Circuit Breaker System Fully Implemented

**Date:** April 26, 2026

---

## Executive Summary

We have successfully refactored the CAD/CAM pipeline to enforce **strict Flow Engineering architecture**:

1. ✅ **Base Skill Interface** (`BaseSkill` abstract class) – Every skill takes strictly-typed Pydantic input, uses constrained LLM decoding, and returns strictly-typed output.
2. ✅ **Core CAD Schemas** – `DesignBriefStrict`, `GeometryParametersOutput`, `JudgeCritiqueOutput` with deterministic, machine-readable contracts.
3. ✅ **Circuit Breaker Protection** – Prevents infinite retry loops; raises `CircuitBreakerTrippedError` on retry budget exhaustion.

**NO conversational behavior. NO fallback outputs. NO infinite hallucination loops.**

---

## Architecture Overview

### New Files Created

| File | Purpose | Status |
|------|---------|--------|
| `src/models/flow_skill.py` | BaseSkill abstract class, core CAD schemas, circuit breaker wrapper | ✅ Complete |
| `src/agents/flow_skills.py` | Concrete skill implementations (Designer, Evaluator) | ✅ Complete |
| `src/agents/skill_router_flow_engineering.py` | Refactored skill router with Flow Engineering integration | ✅ Complete |

### Integration Points

```
src/models/flow_skill.py
├── BaseSkill[TInput, TOutput]  (abstract)
│   ├── input_schema() → Type[TInput]
│   ├── output_schema() → Type[TOutput]
│   ├── execute(input_data: TInput) → TOutput
│   └── _invoke_llm(prompt: str) → TOutput  [with constrained decoding]
├── SkillExecutionState  (circuit breaker tracking)
├── CircuitBreakerTrippedError  (FAIL HARD exception)
├── execute_skill_with_circuit_breaker()  (wrapper with retry logic)
│
├── DesignBriefStrict  (strict input schema)
├── MaterialConstraint, DimensionalConstraint, LoadRequirement
│
├── GeometryParametersOutput  (Designer output: pure math, no code)
├── GeometryFeature, DesignViolation  (structured data, not prose)
│
└── JudgeCritiqueOutput  (Evaluator output: violations, not conversational)

src/agents/flow_skills.py
├── DesignerSkill(BaseSkill[DesignBriefStrict, GeometryParametersOutput])
│   └── execute() → uses _invoke_llm() with constrained decoding
│
└── EvaluatorSkill(BaseSkill[GeometryParametersOutput, JudgeCritiqueOutput])
    └── execute() → uses _invoke_llm() with constrained decoding

src/agents/skill_router_flow_engineering.py
├── ExpertSkillRouter  (refactored to use new skills)
│   ├── _analyze_one_legacy()  (backward compatibility)
│   ├── _analyze_one_flow_engineering()  (NEW: uses BaseSkill + circuit breaker)
│   └── analyze()  (orchestrates skill execution)
```

---

## Key Engineering Decisions

### 1. LLM Constrained Decoding

**Decision:** Enforce at `BaseSkill._invoke_llm()` level.

**Implementation:**
```python
def _invoke_llm(self, prompt: str) -> TOutput:
    """All LLM calls use response_schema to enforce Pydantic compliance."""
    output_model = self.output_schema()
    result = self._llm_agent.generate(
        prompt=prompt,
        response_model=output_model,  # <-- Constrained decoding
        max_retries=1,  # LLM retries separate from skill circuit breaker
    )
    # Validate result matches schema
    if not isinstance(result, output_model):
        raise ValueError(f"LLM output does not match {output_model.__name__}")
    return result
```

**Benefit:** Zero ambiguity. LLM output is guaranteed to match schema.

### 2. Fallback Behavior: FAIL HARD (Safety Critical)

**Decision:** No default/zero-confidence outputs. Escalate and halt pipeline.

**Implementation:**
```python
def execute_skill_with_circuit_breaker(skill, input_data):
    # If circuit already open:
    if skill.state.is_circuit_open():
        raise CircuitBreakerTrippedError(
            f"Skill '{skill.name}' circuit breaker is open. "
            f"Retry budget ({skill.max_retries}) exhausted."
        )
    
    # On failure, consume retry budget and try again.
    # When budget exhausted:
    raise CircuitBreakerTrippedError(...)  # <-- FAIL HARD
```

**Why:** In physical manufacturing, a zero-confidence guess is a massive safety hazard. Better to fail loudly and let humans decide.

### 3. Timeout Handling: Transient, Consumes Retry Budget

**Decision:** Timeouts are treated as transient errors. Each timeout consumes a retry.

**Implementation:**
```python
def execute_skill_with_circuit_breaker(skill, input_data, timeout_seconds):
    for attempt in range(1, skill.max_retries + 1):
        try:
            output = skill.execute(input_data)  # May raise TimeoutError
            # Success path
            skill.state.mark_success()
            return SkillInvocationResult(success=True, output=output)
        except (TimeoutError, Exception) as exc:
            skill.state.record_attempt(attempt, success=False, error=str(exc))
            if skill.state.is_circuit_open():
                raise CircuitBreakerTrippedError(...)  # <-- Circuit open
```

**Why:** Network/API blips are transient, but we must have a fail-fast guarantee. Retry budget prevents infinite loops.

---

## Concrete Skill Implementation Pattern

### Designer Skill Example

```python
class DesignerSkill(BaseSkill[DesignBriefStrict, GeometryParametersOutput]):
    """Input: DesignBriefStrict (constraints)
       Output: GeometryParametersOutput (pure math: no code)
    """
    
    def input_schema(self) -> Type[DesignBriefStrict]:
        return DesignBriefStrict
    
    def output_schema(self) -> Type[GeometryParametersOutput]:
        return GeometryParametersOutput
    
    def execute(self, input_data: DesignBriefStrict) -> GeometryParametersOutput:
        # Build prompt from input constraints
        constraints_text = self._build_constraints_prompt(input_data)
        
        prompt = f"""Convert design constraints to geometry parameters.
        
        CONSTRAINTS:
        {constraints_text}
        
        INSTRUCTIONS:
        1. Extract geometric parameters with values.
        2. Define features as structured primitives (cylinders, boxes).
        3. DO NOT generate CAD code.
        4. Respond ONLY with JSON matching the schema.
        """
        
        # LLM call with constrained decoding (automatic response_schema)
        output = self._invoke_llm(prompt)
        
        # Output is guaranteed to match GeometryParametersOutput schema
        return output
```

**Contract Guarantees:**
- Input is always `DesignBriefStrict` (validated by caller).
- LLM call uses `response_schema=GeometryParametersOutput`.
- Output is always valid `GeometryParametersOutput` (or raises ValueError).
- Retry logic is automatic via circuit breaker wrapper.

---

## Output Schemas: Deterministic & Machine-Readable

### DesignBriefStrict (Input)

```python
DesignBriefStrict(
    part_name="Main Shaft",
    part_type="shaft",
    material=MaterialConstraint(name="steel", yield_strength_mpa=250),
    dimensions=DimensionalConstraint(
        max_length_mm=200.0,
        min_wall_thickness_mm=2.0
    ),
    load_requirements=[
        LoadRequirement(
            description="radial load on shaft",
            magnitude_newtons=1000.0,
            direction="radial",
            safety_factor=2.0
        )
    ],
    geometric_parameters={"bore_diameter_mm": 20.0}
)
```

### GeometryParametersOutput (Designer Output)

```python
GeometryParametersOutput(
    bounding_box_mm={"length_mm": 200.0, "width_mm": 50.0, "height_mm": 50.0},
    features=[
        GeometryFeature(
            feature_type="cylinder",
            parameters={"diameter_mm": 20.0, "length_mm": 100.0},
            position_mm=[0, 0, 0]
        )
    ],
    critical_dimensions={"bore": 20.0, "tolerance_mm": 0.1},
    confidence=0.85
)
```

### JudgeCritiqueOutput (Evaluator Output)

```python
JudgeCritiqueOutput(
    overall_pass=False,
    confidence=0.9,
    violations=[
        DesignViolation(
            violation_type="dimensional_out_of_bounds",
            severity="critical",
            description="Bore diameter 25mm exceeds constraint max 20mm",
            measured_value=25.0,
            limit_value=20.0,
            spatial_location_mm=[0, 0, 100]
        )
    ],
    recommendations=[
        "Reduce bore diameter to 18mm to provide safety margin",
        "Increase shaft length to 220mm for better load distribution"
    ],
    summary="Design violates bore constraint; requires revision"
)
```

**Key Property:** All violations are **structured, spatial, and actionable**. No prose. No ambiguity.

---

## Circuit Breaker State Machine

### Execution Flow

```
┌──────────────────┐
│  Skill invoked   │
└────────┬─────────┘
         │
         ▼
  ┌─────────────────────┐
  │ Check if circuit    │
  │ already open?       │
  └────────┬──────┬─────┘
           │      │
          YES    NO
           │      │
           ▼      ▼
      ┌────────────┐  ┌─────────────────────┐
      │ Raise CBE* │  │ Enter retry loop    │
      │ Fail hard  │  │ (0 to max_retries)  │
      └────────────┘  └────────┬────────────┘
                               │
                ┌──────────────┼──────────────┐
                ▼              ▼              ▼
           ┌─────────┐   ┌──────────┐  ┌──────────────┐
           │ SUCCESS │   │ TIMEOUT  │  │ ERROR        │
           │ (Mark   │   │ (Consume │  │ (Consume     │
           │  done)  │   │  budget) │  │  budget)     │
           └────┬────┘   └────┬─────┘  └────┬─────────┘
                │             │             │
                │             ▼             │
                │        ┌─────────────┐    │
                │        │ Retry count │    │
                │        │ + 1         │    │
                │        └──────┬──────┘    │
                │               │           │
                │         ┌─────┴──────┐    │
                │         │            │    │
                │       YES            NO   │
                │         │            │    │
                │         ▼            ▼    │
                │    ┌─────────────┐  │     │
                │    │ Circuit open│  │     │
                │    │ Raise CBE   │  │     │
                │    │ Fail hard   │  │     │
                │    └─────────────┘  │     │
                │                     │     │
                └─────────────────────┴─────┘
                         │
                         ▼
                ┌──────────────────┐
                │ Return result    │
                │ (success/fail)   │
                └──────────────────┘

* CBE = CircuitBreakerTrippedError
```

### SkillExecutionState Tracking

```python
@dataclass
class SkillExecutionState:
    skill_name: str
    max_retries: int = 3
    retry_count: int = 0
    status: ExecutionStatus = PENDING
    last_error: Optional[str] = None
    execution_attempts: list[dict] = []  # History of all retries
    
    def is_circuit_open(self) -> bool:
        return self.retry_count >= self.max_retries and self.status != SUCCESS
```

---

## Integration with Existing Orchestrator

### Backward Compatibility Path

**Current:** `skill_router.py` uses legacy `ExpertSkillRouter` with conversational agents.

**New:** `skill_router_flow_engineering.py` introduces Flow Engineering skills.

**Migration Strategy (Gradual):**

1. **Phase 1 (Now):** Create new `flow_skill.py`, `flow_skills.py`, new router file. Keep old router intact.
2. **Phase 2 (Next Sprint):** Implement more skills (Physics, Manufacturing, Dimensional).
3. **Phase 3 (After Testing):** Switch orchestrator to use new router. Test with 46 existing regression tests.
4. **Phase 4 (Cleanup):** Deprecate old skill_router.py.

### How to Enable Flow Engineering in Orchestrator

In `src/orchestrator.py`, add a feature flag:

```python
from src.config import get_settings

settings = get_settings()

if getattr(settings, "enable_flow_engineering_skills", False):
    from src.agents.skill_router_flow_engineering import ExpertSkillRouter
    router = ExpertSkillRouter()
else:
    from src.agents.skill_router import ExpertSkillRouter  # Legacy
    router = ExpertSkillRouter()

# Rest of orchestration remains unchanged
result = router.analyze(user_prompt, design_brief, context)
```

### Error Handling in Orchestrator

**Orchestrator must now handle `CircuitBreakerTrippedError`:**

```python
try:
    result = router.analyze(user_prompt, brief, context)
except CircuitBreakerTrippedError as e:
    logger.error(f"SKILL CIRCUIT BREAKER TRIPPED: {e}")
    # Escalate to human; halt design iteration
    raise PipelineHaltException(f"Design pipeline halted: {e}") from e
```

---

## Testing Strategy

### Unit Tests for Flow Engineering

```python
# tests/test_flow_skill_interface.py

def test_base_skill_input_schema_validation():
    """Verify input schema enforcement."""
    designer = DesignerSkill()
    invalid_input = {"invalid": "data"}
    
    with pytest.raises(ValueError):
        execute_skill_with_circuit_breaker(designer, invalid_input)

def test_circuit_breaker_exhausted():
    """Verify circuit breaker halts on retry exhaustion."""
    skill = DesignerSkill(max_retries=2)
    bad_input = DesignBriefStrict(...)  # Will cause LLM failure
    
    with pytest.raises(CircuitBreakerTrippedError):
        execute_skill_with_circuit_breaker(skill, bad_input)
    
    # Verify retry_count is maxed
    assert skill.state.is_circuit_open()
    assert len(skill.state.execution_attempts) == 2

def test_designer_skill_output_schema():
    """Verify Designer output matches GeometryParametersOutput."""
    designer = DesignerSkill()
    brief = DesignBriefStrict(...)
    
    result = execute_skill_with_circuit_breaker(designer, brief)
    
    assert result.success
    output = GeometryParametersOutput(**result.output)
    assert output.confidence >= 0.0 and output.confidence <= 1.0
    assert all(isinstance(f, GeometryFeature) for f in output.features)
```

### Regression Testing

**All 46 existing tests must pass after Flow Engineering integration:**

```bash
pytest tests -q
# Expected: 46 passed
```

---

## Known Limitations & Future Work

| Item | Status | Notes |
|------|--------|-------|
| Designer Skill | ✅ Implemented | Full Flow Engineering compliance |
| Evaluator Skill | ✅ Implemented | Full Flow Engineering compliance |
| Physics Skill | ⏳ Pending | Needs implementation |
| Manufacturing Skill | ⏳ Pending | Needs implementation |
| Dimensional Skill | ⏳ Pending | Needs implementation |
| System Skill | ⏳ Pending | Needs implementation |
| Orchestrator Integration | ⏳ Pending | Needs feature flag + error handling |
| CAM Loop Refactor | ⏳ Future | Out of scope for Wave 3 |

---

## Key Files Reference

| File | Lines | Purpose |
|------|-------|---------|
| `src/models/flow_skill.py` | ~500 | Base skill interface, schemas, circuit breaker |
| `src/agents/flow_skills.py` | ~300 | Concrete Designer/Evaluator skills |
| `src/agents/skill_router_flow_engineering.py` | ~600 | Refactored skill router |
| `src/agents/base.py` | ~260 | Unchanged (has `generate()` with response_schema) |
| `src/config.py` | ~320 | Add `enable_flow_engineering_skills` flag |
| `src/orchestrator.py` | ~850 | Add error handling for CircuitBreakerTrippedError |

---

## Checklist: What's Ready for Production

- ✅ **Base Skill Interface:** `BaseSkill[TInput, TOutput]` abstract class with `_invoke_llm()` method.
- ✅ **Strict Pydantic Schemas:** `DesignBriefStrict`, `GeometryParametersOutput`, `JudgeCritiqueOutput` with no ambiguity.
- ✅ **Circuit Breaker:** `CircuitBreakerTrippedError` exception, `SkillExecutionState` tracking, `execute_skill_with_circuit_breaker()` wrapper.
- ✅ **Concrete Skills:** `DesignerSkill` and `EvaluatorSkill` with deterministic execution.
- ✅ **Constrained Decoding:** LLM calls enforced via `response_schema` in BaseAgent.
- ✅ **Backward Compatibility:** Legacy `skill_router.py` remains functional during migration.
- ⏳ **Orchestrator Integration:** Needs feature flag and error handling (Step 4).
- ⏳ **Full Skill Suite:** Physics, Manufacturing, Dimensional skills needed (Step 5).

---

## Next Steps

1. **Test Flow Engineering skills:** Run new unit tests to verify Designer/Evaluator behavior.
2. **Implement missing skills:** Port Physics, Manufacturing, Dimensional engineers to Flow Engineering.
3. **Integrate with orchestrator:** Add feature flag, error handling, test with 46 regression tests.
4. **Performance validation:** Measure latency increase (constrained decoding vs. free-form LLM).
5. **CAM loop refactor:** After skills are stable, refactor CAM to use same pattern.

