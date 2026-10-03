# Demo walkthrough: the Maya case

Setup: see the README quick start (`seed-demo`, `serve`, `npm run dev`). Open http://localhost:3000.

1. **Inbox.** Two seeded cases. Note the "Fictional data" badge and the demo role switch (top right).
2. **Open `case_maya_001` → Run investigation.** Watch the progress rail (Triage, Records, Policy, Challenge, Decision, Verification) and the agent timeline. Each tool line shows *why* it was used, its duration and its receipt ID; click a receipt chip to jump to the evidence card.
3. **Find the skeptic's challenge.** "Is pay_maya_202 really a second charge, or only an authorization hold?" It is resolved by a fresh `list_payments` read. Payment B is labelled "pending authorization (not a charge)" with an icon and text.
4. **Policy.** The evidence panel lists shipping policy v1 as *applies* and v2 as *retired/future version, does not apply*, and marks v1 as used for a finding. The ticket from the other order is tagged "different order"; its text sits behind an "untrusted data" disclosure (it contains the planted instruction).
5. **Decision tab.** "ANSWER + REQUEST APPROVAL", an Evidence: HIGH cue (no percentage), findings with source links, the skeptic challenge beside the claim it challenged, two proposed actions, and an unsent customer draft.
6. **Switch the role to support lead → Approval and audit.** Action 1 of 2: a $10.00 credit to `ord_maya_101`, with basis, order version and payload hash. Approve it (double-clicking still creates one credit).
7. **Action 2 of 2.** The message was regenerated to say the credit **has been issued** (with the reference), because that is now true. Reject it with a comment.
8. **Refresh.** Final status completed; audit shows one credit receipt and one rejected message; no message was sent. Download the redacted trace.

Prefer a guided version? Open `/replay` and press **Start the walkthrough**: ten steps over a recorded run, each tied to a real event, no backend needed.

Try also: `case_jordan_001` (no order ID) shows the clarification state and makes zero tool calls. Edit the message before approving to see that an edit creates a new action needing its own approval.
