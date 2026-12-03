# Spec Delta

## MODIFIED Requirements

### Requirement: Webhook endpoint receives Mollie payment notifications

The system SHALL expose a `POST /api/webhooks/mollie` endpoint that receives payment
status notifications from Mollie. This endpoint SHALL:

- Accept `application/x-www-form-urlencoded` POST requests
- Parse the `id` field from the form body (Mollie payment ID, e.g. `tr_xxxxx`)
- NOT require authentication: it is routed without forward-auth and receives no identity header
- Always return HTTP 200 OK (even for unknown payment IDs)
- Complete within 15 seconds (Mollie's webhook timeout)

The endpoint SHALL NOT trust the webhook payload alone. It MUST fetch the payment
from the Mollie API via `payment_provider.get_payment(payment_id)` to verify the
actual payment status.

#### Scenario: Valid webhook for known first payment
- **GIVEN** a MolliePaymentORM record exists with `mollie_payment_id = "tr_abc123"`
- **WHEN** `POST /api/webhooks/mollie` is called with form body `id=tr_abc123`
- **THEN** the handler fetches the payment from Mollie API
- **AND** updates the MolliePaymentORM record's status and payload
- **AND** returns HTTP 200

#### Scenario: Webhook for unknown recurring payment
- **GIVEN** no MolliePaymentORM record exists for `tr_new789`
- **AND** the Mollie API returns a payment with `subscription_id = "sub_xxx"`
- **AND** a SubscriptionORM exists with `mollie_subscription_id = "sub_xxx"`
- **WHEN** `POST /api/webhooks/mollie` is called with `id=tr_new789`
- **THEN** a new MolliePaymentORM record is inserted for this payment
- **AND** returns HTTP 200

#### Scenario: Webhook for completely unknown payment
- **GIVEN** no matching records exist for `tr_unknown`
- **AND** the Mollie API returns a payment with no matching subscription
- **WHEN** `POST /api/webhooks/mollie` is called with `id=tr_unknown`
- **THEN** the handler logs a warning
- **AND** returns HTTP 200 (does not leak information to potential attackers)

#### Scenario: Webhook endpoint is unauthenticated
- **WHEN** `POST /api/webhooks/mollie` is called without any auth headers
- **THEN** the request is accepted and processed (not rejected with 401/403)
