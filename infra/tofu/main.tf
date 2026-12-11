# Platformréteg (ADR-0008): kind cluster → névterek → Argo CD és monitoring → titkok.
# Az alkalmazást NEM a tofu telepíti, hanem az Argo CD a Gitből (deploy/gitops/).

resource "kind_cluster" "this" {
  name            = var.cluster_name
  node_image      = var.node_image
  wait_for_ready  = true
  kubeconfig_path = abspath("${path.module}/kubeconfig")

  kind_config {
    kind        = "Cluster"
    api_version = "kind.x-k8s.io/v1alpha4"

    node {
      role = "control-plane"
    }
    node {
      role = "worker"
    }
  }
}

# A providerek a cluster kimeneteiből konfigurálódnak, kubeconfig-fájl olvasása nélkül.
# Ezért kell az első futásnál a clustert külön létrehozni (`make cluster` kezeli).
provider "kubernetes" {
  host                   = kind_cluster.this.endpoint
  client_certificate     = kind_cluster.this.client_certificate
  client_key             = kind_cluster.this.client_key
  cluster_ca_certificate = kind_cluster.this.cluster_ca_certificate
}

provider "helm" {
  kubernetes {
    host                   = kind_cluster.this.endpoint
    client_certificate     = kind_cluster.this.client_certificate
    client_key             = kind_cluster.this.client_key
    cluster_ca_certificate = kind_cluster.this.cluster_ca_certificate
  }
}

resource "kubernetes_namespace_v1" "platform" {
  for_each = toset(["argocd", "monitoring"])

  metadata {
    name = each.key
  }
}

resource "kubernetes_namespace_v1" "app" {
  for_each = var.app_namespaces

  metadata {
    name = each.key
    labels = {
      "app.kubernetes.io/part-of" = "orszem"
    }
  }
}

# ---------------------------------------------------------------- monitoring
resource "random_password" "grafana_admin" {
  length  = 24
  special = false
}

resource "helm_release" "monitoring" {
  name       = "monitoring"
  namespace  = kubernetes_namespace_v1.platform["monitoring"].metadata[0].name
  repository = "https://prometheus-community.github.io/helm-charts"
  chart      = "kube-prometheus-stack"
  version    = var.monitoring_chart_version
  timeout    = 900

  values = [file("${path.module}/values/monitoring.yaml")]

  set_sensitive {
    name  = "grafana.adminPassword"
    value = random_password.grafana_admin.result
  }
}

# ---------------------------------------------------------------- Argo CD
resource "helm_release" "argocd" {
  name       = "argocd"
  namespace  = kubernetes_namespace_v1.platform["argocd"].metadata[0].name
  repository = "https://argoproj.github.io/argo-helm"
  chart      = "argo-cd"
  version    = var.argocd_chart_version
  timeout    = 600

  values = [file("${path.module}/values/argocd.yaml")]
}

# ---------------------------------------------------------------- titkok (ADR-0007)
# A titkok itt keletkeznek, clusterenként újak; a Gitben nem szerepelnek semmilyen
# (titkosított) formában sem. Tiszta gépen `make cluster` után azonnal működő rendszer van.
resource "random_password" "database" {
  for_each = var.app_namespaces

  length  = 32
  special = false
}

resource "random_password" "bootstrap_api_key" {
  for_each = var.app_namespaces

  length  = 40
  special = false
}

resource "kubernetes_secret_v1" "orszem" {
  for_each = var.app_namespaces

  metadata {
    name      = "orszem-secrets"
    namespace = kubernetes_namespace_v1.app[each.key].metadata[0].name
  }

  data = {
    DATABASE_PASSWORD = random_password.database[each.key].result
    BOOTSTRAP_API_KEY = random_password.bootstrap_api_key[each.key].result
  }
}
