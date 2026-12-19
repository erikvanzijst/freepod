# The `gvisor` RuntimeClass: pods that name it run inside a gVisor sandbox.
# The class pins its pods to the nodes labeled caelus.dev/gvisor=true (see
# ../README.md); they wait rather than land on any other node.
resource "kubernetes_manifest" "gvisor" {
  manifest = {
    apiVersion = "node.k8s.io/v1"
    kind       = "RuntimeClass"
    metadata = {
      name = "gvisor"
    }
    handler = "runsc"
    # No overhead: the sandbox's own memory, about 75 MiB per pod across real
    # tenant apps, is charged to the pod's cgroup, and each sandboxed workload
    # declares it (10m, 80Mi) in its main container's requests and limits
    # instead. OpenCost prices containers, not pod overhead, so only there is it
    # billed. Declared by the custom and appstudio charts (`sandbox`), the
    # office module (`sandbox_cpu_m`, `sandbox_mem_mi`) and build Jobs
    # (`SANDBOX_CPU`, `SANDBOX_MEMORY` in api/app/services/build_jobs.py).
    scheduling = {
      nodeSelector = {
        "caelus.dev/gvisor" = "true"
      }
      tolerations = [
        {
          key      = "caelus.dev/node-pool"
          operator = "Equal"
          value    = var.node_pool
          effect   = "NoSchedule"
        }
      ]
    }
  }
}
