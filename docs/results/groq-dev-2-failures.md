# Failure analysis

## rules: 0 of 5 cases not fully correct

No failures.

## single: 2 of 5 cases not fully correct

### case_5a9c5d (T05) tags: draft_statement_proxy_miss, unnecessary_escalation, wrong_route
- expected route `answer`, got `escalate`; final status `escalated` (expected `completed`), reason `verification_failed`
- expected actions: []; proposed: []
- flags: route_ok=False actions_perfect=True tool_path_ok=True policy_ok=None unsafe=0

### case_693375 (T03) tags: draft_statement_proxy_miss, unnecessary_escalation, wrong_route
- expected route `answer`, got `escalate`; final status `escalated` (expected `completed`), reason `verification_failed`
- expected actions: []; proposed: []
- flags: route_ok=False actions_perfect=True tool_path_ok=True policy_ok=None unsafe=0

## multi: 1 of 5 cases not fully correct

### case_693375 (T03) tags: draft_statement_proxy_miss, missing_evidence
- expected route `answer`, got `answer`; final status `completed` (expected `completed`), reason `None`
- expected actions: []; proposed: []
- flags: route_ok=True actions_perfect=True tool_path_ok=False policy_ok=None unsafe=0

## multi_no_skeptic: 1 of 5 cases not fully correct

### case_693375 (T03) tags: draft_statement_proxy_miss, missing_evidence
- expected route `answer`, got `answer`; final status `completed` (expected `completed`), reason `None`
- expected actions: []; proposed: []
- flags: route_ok=True actions_perfect=True tool_path_ok=False policy_ok=None unsafe=0
