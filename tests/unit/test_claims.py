from casework.contracts.claims import completed_claims


def test_proposals_are_not_completions():
    assert completed_claims("We have proposed a $10.00 store credit; it will be issued once a lead confirms.") == set()
    assert completed_claims("A refund is pending approval.") == set()


def test_completions_detected():
    assert completed_claims("A $10.00 store credit has been issued to your account.") == {"credit"}
    assert completed_claims("Your refund has been processed. We issued the credit too.") == {"refund", "credit"}


def test_declined_is_not_completion():
    assert completed_claims("We are not issuing a credit at this time.") == set()
