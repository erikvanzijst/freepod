package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"slices"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
)

// codeTTL is how long a sign-in code may take to travel from the broker to the
// app host and be redeemed. It is one redirect; a minute is generous.
const codeTTL = 60 * time.Second

// disclosedClaims is what every sign-in discloses, as headers or claims. A
// consent recorded for fewer claims than a sign-in discloses does not count.
var disclosedClaims = []string{"sub", "email", "name"}

// claimsFor is what a sign-in discloses about id: disclosedClaims, and the
// account's handle when it holds one.
func claimsFor(id identity) []string {
	if id.Handle == "" {
		return disclosedClaims
	}
	return append(slices.Clone(disclosedClaims), "preferred_username")
}

type codeRecord struct {
	Host       string
	Subject    string
	Email      string
	Name       string
	Handle     string
	ReturnPath string
	NonceHash  []byte
	// KeycloakSID is empty in codes issued before sign-ins named it.
	KeycloakSID string
}

// oidcCode is an authorization code the provider issued, bound to the client
// and the redirect URI it was issued for (D5).
type oidcCode struct {
	DeploymentID  string
	RedirectURI   string
	Subject       string
	Email         string
	Name          string
	Handle        string
	Nonce         string
	CodeChallenge string
	AuthTime      time.Time
	// SID is the session ID the ID token gives the app (D3); empty in codes
	// issued before sign-ins named it.
	SID string
	// KeycloakSID is the session the code was issued in; empty in codes
	// issued before refresh tokens.
	KeycloakSID string
}

// signIn is a deployment a Keycloak session signed in to through the
// provider, with what its logout token names.
type signIn struct {
	DeploymentID string
	Subject      string
	SID          string
}

// endedSession is a Keycloak session that has ended, and when.
type endedSession struct {
	ID string
	At time.Time
}

// Retention of the sign-out records (D9). Neither can matter for longer: a
// Keycloak session lasts at most the realm's sso_session_max_lifespan
// (tf/deps/keycloak-config/realm.tf), and a header session sessionTTL.
const (
	signInRetention = 720 * time.Hour
	endedRetention  = 7 * 24 * time.Hour
)

// A refresh token lives as long as the Keycloak session it came from would:
// the realm's sso_session_idle_timeout without use, and its
// sso_session_max_lifespan after auth_time (tf/deps/keycloak-config/realm.tf).
const (
	refreshIdleTTL     = 168 * time.Hour
	refreshMaxLifespan = 720 * time.Hour
)

// headerApp is a deployment whose serving release enables header
// authentication, as eligible finds it.
type headerApp struct {
	ID string
	// Listed is `auth.access: listed`, or any access the platform does not
	// recognize (D2).
	Listed bool
	// Platform is the platform's own host, which has no deployment record.
	Platform bool
}

// accessEntry is one person on a deployment's access list. Subject is empty
// until someone signs in with the entry (D3).
type accessEntry struct {
	ID      string
	Email   string
	Subject string
}

// accessList is everything admit needs: the owner, then the list.
type accessList struct {
	OwnerEmail string
	// OwnerSubject is the Keycloak subject the owner's record is bound to,
	// empty until the platform has bound it.
	OwnerSubject string
	Entries      []accessEntry
}

type store interface {
	// eligible returns the deployment whose hostname is exactly host and whose
	// applied release has header authentication enabled, or ok=false.
	eligible(ctx context.Context, host string) (app headerApp, ok bool, err error)
	// accessList returns a deployment's owner and access list entries.
	accessList(ctx context.Context, deploymentID string) (accessList, error)
	// identity returns a deployment's name and effective icon.
	identity(ctx context.Context, deploymentID string) (appIdentity, error)
	// bindEntry ties an unbound entry to subject, and reports whether this
	// call did.
	bindEntry(ctx context.Context, entryID, subject, name string) (bool, error)
	hasConsent(ctx context.Context, subject, deploymentID string, claims []string) (bool, error)
	recordConsent(ctx context.Context, subject, deploymentID string, claims []string) error
	insertCode(ctx context.Context, codeHash []byte, c codeRecord) error
	// redeemCode deletes the code whatever happens next and reports whether it
	// existed and had not yet expired.
	redeemCode(ctx context.Context, codeHash []byte) (c codeRecord, fresh bool, found bool, err error)
	// ssoClient returns the deployment with this ID when it is an OIDC client
	// (D2), or ok=false.
	ssoClient(ctx context.Context, deploymentID string) (c ssoClient, ok bool, err error)
	// insertOIDCCode records the sign-in the code completes against
	// keycloakSID and stores the code, in one transaction (D5). A deployment
	// keeps the sid it was first given in that session, whatever c.SID now
	// says, so a key rotation cannot split one browser's sessions.
	insertOIDCCode(ctx context.Context, codeHash []byte, c oidcCode, keycloakSID string) error
	// redeemOIDCCode deletes the code whatever happens next, as redeemCode does.
	redeemOIDCCode(ctx context.Context, codeHash []byte) (c oidcCode, fresh bool, found bool, err error)
	// signInSID returns the sid of the sign-in keycloakSID made at a
	// deployment, or ok=false once there is none.
	signInSID(ctx context.Context, keycloakSID, deploymentID string) (sid string, ok bool, err error)
	// deploymentLive reports whether the deployment exists and is not deleted.
	deploymentLive(ctx context.Context, deploymentID string) (bool, error)
	// handle returns the handle of the platform account bound to subject, or
	// "" when there is no such account or it holds none.
	handle(ctx context.Context, subject string) (string, error)
	// purgeExpiredCodes removes expired codes of both kinds.
	purgeExpiredCodes(ctx context.Context) (int64, error)
	// endSession records keycloakSID as ended, and removes and returns the
	// sign-ins it made, in one transaction (D6). Ending it again returns none.
	endSession(ctx context.Context, keycloakSID string) ([]signIn, error)
	// endedSessions returns the sessions that ended at or after since.
	endedSessions(ctx context.Context, since time.Time) ([]endedSession, error)
	// purgeSignOuts removes sign-ins and ended sessions past their retention.
	purgeSignOuts(ctx context.Context) (int64, error)
}

// pgStore hardwires its queries against the platform schema, as ssh-auth does;
// the role in tf/app/caelus/app-auth-bootstrap.sql grants exactly the columns
// named here and nothing else.
type pgStore struct {
	pool *pgxpool.Pool
	log  *slog.Logger
	// noticeKind is invitationAcceptedKind; tests change it to make the outbox refuse.
	noticeKind string
}

func openPool(ctx context.Context, dsn string, maxConns int32) (*pgxpool.Pool, error) {
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil {
		return nil, fmt.Errorf("database url: %w", err)
	}
	cfg.MaxConns = maxConns
	cfg.ConnConfig.RuntimeParams["application_name"] = "app-auth"
	cfg.ConnConfig.RuntimeParams["statement_timeout"] = "3000"
	return pgxpool.NewWithConfig(ctx, cfg)
}

// The timestamp columns are naive UTC, as everywhere in the platform schema,
// so every time is computed in SQL rather than sent from here.
const nowUTC = `(now() AT TIME ZONE 'utc')`

// effective reads one `auth` key as the reconciler merges it for Helm: the
// release's user value over the template's system value, which is only a
// default, over the contract's default (D2). That is what the applied release
// rendered, so it is what the edge enforces, for any product. A template that
// must not be overridden leaves the key out of its user schema.
func effective(key, fallback string) string {
	return `coalesce(r.values_json::jsonb #>> '{auth,` + key + `}',
	                 t.system_values_json::jsonb #>> '{auth,` + key + `}', '` + fallback + `')`
}

var (
	authEnabled  = `(` + effective("enabled", "false") + `)::boolean`
	authProtocol = effective("protocol", "header")
	authAccess   = effective("access", "anyone")
)

func (s *pgStore) eligible(ctx context.Context, host string) (headerApp, bool, error) {
	var app headerApp
	var access string
	err := s.pool.QueryRow(ctx, `
		SELECT d.id::text, `+authAccess+`
		  FROM deployment d
		  JOIN deployment_release r        ON r.id = d.applied_release_id
		  JOIN product_template_version t  ON t.id = r.template_id
		 WHERE lower(d.hostname) = lower($1)
		   AND d.status <> 'deleted'
		   AND `+authEnabled+`
		   AND `+authProtocol+` = 'header'
		 LIMIT 1`, host).Scan(&app.ID, &access)
	if errors.Is(err, pgx.ErrNoRows) {
		return headerApp{}, false, nil
	}
	if err != nil {
		return headerApp{}, false, err
	}
	app.Listed = access != "anyone"
	return app, true, nil
}

func (s *pgStore) identity(ctx context.Context, deploymentID string) (appIdentity, error) {
	var id appIdentity
	err := s.pool.QueryRow(ctx, `
		SELECT d.display_name, coalesce(d.rel_icon_path, p.rel_icon_path, '')
		  FROM deployment d
		  JOIN deployment_release r        ON r.id = d.applied_release_id
		  JOIN product_template_version t  ON t.id = r.template_id
		  JOIN product p                   ON p.id = t.product_id
		 WHERE d.id = $1::uuid`, deploymentID).Scan(&id.Name, &id.IconPath)
	return id, err
}

func (s *pgStore) accessList(ctx context.Context, deploymentID string) (accessList, error) {
	var l accessList
	if err := s.pool.QueryRow(ctx, `
		SELECT u.email, coalesce(u.keycloak_subject, '')
		  FROM deployment d JOIN "user" u ON u.id = d.user_id WHERE d.id = $1::uuid`,
		deploymentID).Scan(&l.OwnerEmail, &l.OwnerSubject); err != nil {
		return accessList{}, err
	}
	rows, err := s.pool.Query(ctx, `
		SELECT id::text, email, coalesce(subject, '') FROM app_access_entry WHERE deployment_id = $1::uuid`,
		deploymentID)
	if err != nil {
		return accessList{}, err
	}
	l.Entries, err = pgx.CollectRows(rows, func(row pgx.CollectableRow) (accessEntry, error) {
		var e accessEntry
		return e, row.Scan(&e.ID, &e.Email, &e.Subject)
	})
	return l, err
}

func (s *pgStore) handle(ctx context.Context, subject string) (string, error) {
	var handle string
	err := s.pool.QueryRow(ctx, `
		SELECT coalesce(handle, '') FROM "user"
		 WHERE keycloak_subject = $1 AND deleted_at IS NULL`, subject).Scan(&handle)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", nil
	}
	return handle, err
}

func (s *pgStore) bindEntry(ctx context.Context, entryID, subject, name string) (bool, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return false, err
	}
	defer tx.Rollback(ctx)
	var deploymentID, email string
	err = tx.QueryRow(ctx, `
		UPDATE app_access_entry SET subject = $2, name = $3, bound_at = `+nowUTC+`
		 WHERE id = $1::uuid AND subject IS NULL
		RETURNING deployment_id::text, email`, entryID, subject, nullable(name)).Scan(&deploymentID, &email)
	var pgErr *pgconn.PgError
	switch {
	case errors.Is(err, pgx.ErrNoRows):
		return false, nil
	case errors.As(err, &pgErr) && pgErr.Code == "23505":
		// Another entry of the deployment holds this subject already.
		return false, nil
	case err != nil:
		return false, err
	}
	if err := s.queueInvitationAccepted(ctx, tx, entryID, deploymentID, email, name); err != nil {
		s.log.Warn("invitation accepted notice lost", "entry", entryID, "err", err)
	}
	return true, tx.Commit(ctx)
}

// queueInvitationAccepted queues the owner's notice under a savepoint, so a refusal
// loses the notice and never the binding (access-first-sign-in-notice D1).
func (s *pgStore) queueInvitationAccepted(ctx context.Context, tx pgx.Tx, entryID, deploymentID, email, name string) error {
	sp, err := tx.Begin(ctx)
	if err != nil {
		return err
	}
	defer sp.Rollback(ctx)
	var ownerID int64
	var hostname string
	if err := sp.QueryRow(ctx, `SELECT user_id, hostname FROM deployment WHERE id = $1::uuid`,
		deploymentID).Scan(&ownerID, &hostname); err != nil {
		return err
	}
	n := invitationAcceptedNotice(email, name, hostname)
	if _, err := sp.Exec(ctx, `
		INSERT INTO notification_outbox
		  (kind, recipient_user_id, subject, heading, body, action_label, action_url, reason, dedupe_key)
		VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
		ON CONFLICT DO NOTHING`,
		s.noticeKind, ownerID, n.Subject, n.Heading, n.Body, n.ActionLabel, n.ActionURL, n.Reason,
		"invitation-accepted:"+entryID); err != nil {
		return err
	}
	return sp.Commit(ctx)
}

func (s *pgStore) hasConsent(ctx context.Context, subject, deploymentID string, claims []string) (bool, error) {
	var ok bool
	err := s.pool.QueryRow(ctx, `
		SELECT EXISTS (
		  SELECT 1 FROM app_auth_consent
		   WHERE subject = $1 AND deployment_id = $2::uuid AND claims @> $3::text[])`,
		subject, deploymentID, claims).Scan(&ok)
	return ok, err
}

// recordConsent replaces rather than upserts: the role has no UPDATE, on
// purpose, and a delete and insert in one transaction is the same thing.
func (s *pgStore) recordConsent(ctx context.Context, subject, deploymentID string, claims []string) error {
	return pgx.BeginFunc(ctx, s.pool, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx,
			`DELETE FROM app_auth_consent WHERE subject = $1 AND deployment_id = $2::uuid`,
			subject, deploymentID); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, `
			INSERT INTO app_auth_consent (subject, deployment_id, claims, granted_at)
			VALUES ($1, $2::uuid, $3::text[], `+nowUTC+`)`,
			subject, deploymentID, claims)
		return err
	})
}

func (s *pgStore) insertCode(ctx context.Context, codeHash []byte, c codeRecord) error {
	_, err := s.pool.Exec(ctx, `
		INSERT INTO app_auth_code
		  (code_hash, host, subject, email, name, preferred_username, return_path, nonce_hash, keycloak_sid, expires_at)
		VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, `+nowUTC+` + make_interval(secs => $10))`,
		codeHash, c.Host, c.Subject, c.Email, c.Name, nullable(c.Handle), c.ReturnPath, c.NonceHash, nullable(c.KeycloakSID), codeTTL.Seconds())
	return err
}

func (s *pgStore) redeemCode(ctx context.Context, codeHash []byte) (codeRecord, bool, bool, error) {
	var c codeRecord
	var fresh bool
	err := s.pool.QueryRow(ctx, `
		DELETE FROM app_auth_code WHERE code_hash = $1
		RETURNING host, subject, email, name, coalesce(preferred_username, ''), return_path, nonce_hash,
		          coalesce(keycloak_sid, ''), expires_at > `+nowUTC,
		codeHash).Scan(&c.Host, &c.Subject, &c.Email, &c.Name, &c.Handle, &c.ReturnPath, &c.NonceHash, &c.KeycloakSID, &fresh)
	if errors.Is(err, pgx.ErrNoRows) {
		return codeRecord{}, false, false, nil
	}
	if err != nil {
		return codeRecord{}, false, false, err
	}
	return c, fresh, true, nil
}

func (s *pgStore) purgeExpiredCodes(ctx context.Context) (int64, error) {
	var n int64
	for _, table := range []string{"app_auth_code", "app_auth_oidc_code"} {
		tag, err := s.pool.Exec(ctx, `DELETE FROM `+table+` WHERE expires_at < `+nowUTC)
		if err != nil {
			return n, err
		}
		n += tag.RowsAffected()
	}
	return n, nil
}

// ssoClient reads the switch as eligible does, but keyed by deployment ID, for
// `auth.protocol: oidc`, and only from a template that declares its callback
// paths. Everything under `auth.oidc` is read from system values alone (D1).
func (s *pgStore) ssoClient(ctx context.Context, deploymentID string) (ssoClient, bool, error) {
	if !clientIDPattern.MatchString(deploymentID) {
		return ssoClient{}, false, nil
	}
	var hostname, access, logoutPath string
	var paths, natives []byte
	var pkce bool
	err := s.pool.QueryRow(ctx, `
		SELECT d.hostname,
		       t.system_values_json::jsonb #> '{auth,oidc,redirectPaths}',
		       t.system_values_json::jsonb #> '{auth,oidc,nativeRedirectUris}',
		       coalesce(t.system_values_json::jsonb #>> '{auth,oidc,backchannelLogoutPath}', ''),
		       coalesce(t.system_values_json::jsonb #>> '{auth,oidc,pkce}', '') <> 'false',
		       `+authAccess+`
		  FROM deployment d
		  JOIN deployment_release r        ON r.id = d.applied_release_id
		  JOIN product_template_version t  ON t.id = r.template_id
		 WHERE d.id = $1::uuid
		   AND d.status <> 'deleted'
		   AND d.hostname IS NOT NULL
		   AND `+authEnabled+`
		   AND `+authProtocol+` = 'oidc'`, deploymentID).Scan(&hostname, &paths, &natives, &logoutPath, &pkce, &access)
	if errors.Is(err, pgx.ErrNoRows) {
		return ssoClient{}, false, nil
	}
	if err != nil {
		return ssoClient{}, false, err
	}
	c, ok := newSSOClient(deploymentID, hostname, json.RawMessage(paths), json.RawMessage(natives), logoutPath, pkce)
	c.Listed = access != "anyone"
	return c, ok, nil
}

func nullable(s string) *string {
	if s == "" {
		return nil
	}
	return &s
}

func (s *pgStore) insertOIDCCode(ctx context.Context, codeHash []byte, c oidcCode, keycloakSID string) error {
	return pgx.BeginFunc(ctx, s.pool, func(tx pgx.Tx) error {
		if err := tx.QueryRow(ctx, `
			INSERT INTO app_auth_sign_in (keycloak_sid, deployment_id, subject, sid, signed_in_at)
			VALUES ($1, $2::uuid, $3, $4, `+nowUTC+`)
			ON CONFLICT (keycloak_sid, deployment_id)
			DO UPDATE SET subject = excluded.subject, signed_in_at = excluded.signed_in_at
			RETURNING sid`,
			keycloakSID, c.DeploymentID, c.Subject, c.SID).Scan(&c.SID); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, `
			INSERT INTO app_auth_oidc_code
			  (code_hash, deployment_id, redirect_uri, subject, email, name, preferred_username, nonce, code_challenge, sid, keycloak_sid, auth_time, expires_at)
			VALUES ($1, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, `+nowUTC+` + make_interval(secs => $13))`,
			codeHash, c.DeploymentID, c.RedirectURI, c.Subject, c.Email, c.Name, nullable(c.Handle),
			nullable(c.Nonce), nullable(c.CodeChallenge), c.SID, nullable(keycloakSID), c.AuthTime.UTC(), codeTTL.Seconds())
		return err
	})
}

func (s *pgStore) endSession(ctx context.Context, keycloakSID string) ([]signIn, error) {
	var out []signIn
	err := pgx.BeginFunc(ctx, s.pool, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `
			INSERT INTO app_auth_ended_session (keycloak_sid, ended_at) VALUES ($1, `+nowUTC+`)
			ON CONFLICT DO NOTHING`, keycloakSID); err != nil {
			return err
		}
		rows, err := tx.Query(ctx, `
			DELETE FROM app_auth_sign_in WHERE keycloak_sid = $1
			RETURNING deployment_id::text, subject, sid`, keycloakSID)
		if err != nil {
			return err
		}
		out, err = pgx.CollectRows(rows, func(row pgx.CollectableRow) (signIn, error) {
			var s signIn
			return s, row.Scan(&s.DeploymentID, &s.Subject, &s.SID)
		})
		return err
	})
	if err != nil {
		return nil, err
	}
	return out, nil
}

func (s *pgStore) endedSessions(ctx context.Context, since time.Time) ([]endedSession, error) {
	rows, err := s.pool.Query(ctx, `
		SELECT keycloak_sid, ended_at FROM app_auth_ended_session WHERE ended_at >= $1`, since.UTC())
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, func(row pgx.CollectableRow) (endedSession, error) {
		var e endedSession
		return e, row.Scan(&e.ID, &e.At)
	})
}

func (s *pgStore) purgeSignOuts(ctx context.Context) (int64, error) {
	var n int64
	for _, p := range []struct {
		table, column string
		retention     time.Duration
	}{
		{"app_auth_sign_in", "signed_in_at", signInRetention},
		{"app_auth_ended_session", "ended_at", endedRetention},
	} {
		tag, err := s.pool.Exec(ctx, `DELETE FROM `+p.table+` WHERE `+p.column+` < `+nowUTC+` - make_interval(secs => $1)`,
			p.retention.Seconds())
		if err != nil {
			return n, err
		}
		n += tag.RowsAffected()
	}
	return n, nil
}

func (s *pgStore) redeemOIDCCode(ctx context.Context, codeHash []byte) (oidcCode, bool, bool, error) {
	var c oidcCode
	var nonce, challenge *string
	var fresh bool
	err := s.pool.QueryRow(ctx, `
		DELETE FROM app_auth_oidc_code WHERE code_hash = $1
		RETURNING deployment_id::text, redirect_uri, subject, email, name, coalesce(preferred_username, ''),
		          nonce, code_challenge, coalesce(sid, ''), coalesce(keycloak_sid, ''), auth_time, expires_at > `+nowUTC,
		codeHash).Scan(&c.DeploymentID, &c.RedirectURI, &c.Subject, &c.Email, &c.Name, &c.Handle,
		&nonce, &challenge, &c.SID, &c.KeycloakSID, &c.AuthTime, &fresh)
	if errors.Is(err, pgx.ErrNoRows) {
		return oidcCode{}, false, false, nil
	}
	if err != nil {
		return oidcCode{}, false, false, err
	}
	if nonce != nil {
		c.Nonce = *nonce
	}
	if challenge != nil {
		c.CodeChallenge = *challenge
	}
	return c, fresh, true, nil
}

func (s *pgStore) signInSID(ctx context.Context, keycloakSID, deploymentID string) (string, bool, error) {
	if !clientIDPattern.MatchString(deploymentID) {
		return "", false, nil
	}
	var sid string
	err := s.pool.QueryRow(ctx, `
		SELECT sid FROM app_auth_sign_in WHERE keycloak_sid = $1 AND deployment_id = $2::uuid`,
		keycloakSID, deploymentID).Scan(&sid)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", false, nil
	}
	if err != nil {
		return "", false, err
	}
	return sid, true, nil
}

func (s *pgStore) deploymentLive(ctx context.Context, deploymentID string) (bool, error) {
	if !clientIDPattern.MatchString(deploymentID) {
		return false, nil
	}
	var live bool
	err := s.pool.QueryRow(ctx, `
		SELECT EXISTS (SELECT 1 FROM deployment WHERE id = $1::uuid AND status <> 'deleted')`,
		deploymentID).Scan(&live)
	return live, err
}
