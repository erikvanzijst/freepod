from __future__ import annotations

from app.provisioner import HelmReleaseOperationResult


class FakeProvisioner:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.raise_on_upgrade: Exception | None = None
        self.helm_revisions: dict[str, int] = {}
        self.raise_on_sweep: Exception | None = None

    def ensure_namespace(self, *, name: str):
        self.calls.append(("ensure_namespace", {"name": name}))
        return None

    def ensure_tenant_network_policies(
        self, *, namespace: str, labels=None, system_values_json=None
    ):
        self.calls.append(("ensure_tenant_network_policies", {"namespace": namespace}))
        return None

    def helm_upgrade_install(
        self,
        *,
        release_name: str,
        namespace: str,
        chart_ref: str,
        chart_version: str,
        chart_digest: str | None,
        values: dict,
        timeout: int,
        atomic: bool,
        wait: bool,
        hostname: str | None = None,
        render: str = "normal",
        parking_host: str = "",
        parking_port: int = 8000,
        storage_class: str | None = None,
    ):
        self.calls.append(
            (
                "helm_upgrade_install",
                {
                    "release_name": release_name,
                    "namespace": namespace,
                    "chart_ref": chart_ref,
                    "chart_version": chart_version,
                    "chart_digest": chart_digest,
                    "values": values,
                    "timeout": timeout,
                    "atomic": atomic,
                    "wait": wait,
                    "hostname": hostname,
                    "render": render,
                    "parking_host": parking_host,
                    "parking_port": parking_port,
                    "storage_class": storage_class,
                },
            )
        )
        if self.raise_on_upgrade is not None:
            raise self.raise_on_upgrade
        # A real Helm apply reports the revision it produced, which the
        # reconciler records on the release. Counted per release name so a
        # second apply of the same deployment reads 2, as Helm's would.
        self.helm_revisions[release_name] = self.helm_revisions.get(release_name, 0) + 1
        return HelmReleaseOperationResult(
            release_name=release_name,
            namespace=namespace,
            changed=True,
            status="deployed",
            revision=self.helm_revisions[release_name],
        )

    def keep_volumes(self, *, namespace: str):
        self.calls.append(("keep_volumes", {"namespace": namespace}))

    def sweep_stopped_workloads(self, *, namespace: str):
        self.calls.append(("sweep_stopped_workloads", {"namespace": namespace}))
        if self.raise_on_sweep is not None:
            raise self.raise_on_sweep
        return []

    def helm_uninstall(self, *, release_name: str, namespace: str, timeout: int, wait: bool):
        self.calls.append(
            (
                "helm_uninstall",
                {"release_name": release_name, "namespace": namespace, "timeout": timeout, "wait": wait},
            )
        )
        return None

    def delete_secrets_by_label(
        self, *, namespace: str, selector: str, except_name: str | None = None
    ):
        self.calls.append(
            (
                "delete_secrets_by_label",
                {"namespace": namespace, "selector": selector, "except_name": except_name},
            )
        )
        return None

    def delete_namespace(self, *, name: str):
        self.calls.append(("delete_namespace", {"name": name}))
        return None

    def upsert_secret(
        self,
        *,
        namespace: str,
        name: str,
        string_data: dict[str, str],
        labels: dict[str, str],
        secret_type: str = "Opaque",
        annotations: dict[str, str] | None = None,
    ):
        call = {
            "namespace": namespace,
            "name": name,
            "string_data": string_data,
            "labels": labels,
            "secret_type": secret_type,
        }
        if annotations:
            call["annotations"] = annotations
        self.calls.append(("upsert_secret", call))
        return None
