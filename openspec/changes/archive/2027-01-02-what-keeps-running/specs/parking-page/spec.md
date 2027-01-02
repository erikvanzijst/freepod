# parking-page

## MODIFIED Requirements

### Requirement: Browser navigations get a branded page

A request whose method is `GET`, whose `Accept` header contains `text/html` and which has no `Upgrade` header SHALL receive an HTML page in the layout and design of the `custom` product's placeholder page. It SHALL state that the app at the requested hostname is stopped and that its owner can see why on the Freepod dashboard, with a link. It SHALL NOT say who stopped it, why, or anything about its data. Any other request SHALL receive the same text as `text/plain; charset=utf-8`.

#### Scenario: A browser

- **WHEN** a `GET` request accepts `text/html`
- **THEN** the body is the branded "stopped" page naming the requested hostname

#### Scenario: A sync client

- **WHEN** the request accepts only `application/json`
- **THEN** the body is `text/plain` stating that the app is stopped

#### Scenario: Stopped because nothing pays for it

- **WHEN** a visitor opens an app that the platform stopped because the allowance is used up
- **THEN** the page is the same as for an app that its owner stopped
