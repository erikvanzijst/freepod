resource "helm_release" "opencost" {
  name      = "opencost"
  namespace = var.namespace
  # Direct .tgz URL rather than `repository` + bare chart name, for the reason
  # spelled out in ../prometheus/prometheus.tf. Bump the version in the URL on
  # upgrade (latest: https://github.com/opencost/opencost-helm-chart/releases).
  chart = "https://github.com/opencost/opencost-helm-chart/releases/download/opencost-2.5.32/opencost-2.5.32.tgz"

  # https://github.com/opencost/opencost-helm-chart/blob/main/charts/opencost/values.yaml
  values = [
    yamlencode({
      # OpenCost's cost model is a two-stage pipeline: it publishes its own
      # `container_cpu_allocation` / `container_memory_allocation_bytes`
      # (max(request, usage) per container per minute) and its /allocation API
      # reads those back out of Prometheus. Unscraped, cpuCoreHours silently
      # degrades to requests only.
      service = {
        annotations = {
          "prometheus.io/scrape" = "true"
          "prometheus.io/port"   = "9003"
        }
      }

      opencost = {
        exporter = {
          resources = {
            requests = { cpu = "10m", memory = "192Mi" }
          }
        }
        ui = {
          resources = {
            requests = { cpu = "1m", memory = "16Mi" }
          }
        }

        prometheus = {
          internal = {
            enabled     = true
            serviceName = "prometheus-server"
            # Prometheus runs in this same namespace; the chart defaults to
            # `prometheus-system`.
            namespaceName = var.namespace
            port          = 80
            scheme        = "http"
          }
        }

        # The same rates as the usage ledger's usage_rate table, so OpenCost's
        # dashboards agree with Settings -> Usage.
        #
        # CPU: OpenCost's default CPU:RAM weighting rescaled to the Hetzner Cloud
        # CCX33 price level (8 dedicated vCPU, 32 GiB, EUR 138.49/mo ex VAT,
        # 15 June 2026): 0.031611 * 138.49 / (730 * (0.031611 * 8 + 0.004237 * 32)).
        #
        # RAM: EUR 4.50 per GiB-month (730 h). This rate pays retail rent for
        # rented Hetzner AX or Scaleway Elastic Metal servers at about 50% of RAM
        # sold.
        #
        # UNITS: CPU per vCPU-hour, RAM per GiB-hour, storage per GB-hour
        # (Hetzner Volumes at EUR 0.0572/GB/month). Egress is 0 because EU plans
        # include 20 TB and we are nowhere near it.
        #
        # OpenCost has no notion of currency: the dashboard renders these as
        # dollars, and they are euros.
        customPricing = {
          enabled = true
          costModel = {
            description           = "Freepod usage rates, EUR ex VAT"
            CPU                   = "0.015437"
            RAM                   = "0.006164"
            storage               = "0.00007836"
            GPU                   = "0"
            zoneNetworkEgress     = "0"
            regionNetworkEgress   = "0"
            internetNetworkEgress = "0"
          }
        }
      }
    })
  ]
}
