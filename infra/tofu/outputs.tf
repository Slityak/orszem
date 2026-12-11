output "kubeconfig_path" {
  description = "A cluster kubeconfigja (gitignore-olt); export KUBECONFIG=<ez>"
  value       = kind_cluster.this.kubeconfig_path
}

# Jelszót szándékosan nem adunk ki outputként, csak a lekérdező parancsot.
output "argocd_admin_password_command" {
  value = "kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d"
}

output "grafana_admin_password_command" {
  value = "kubectl -n monitoring get secret monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 -d"
}

output "api_key_command" {
  value = "kubectl -n orszem-dev get secret orszem-secrets -o jsonpath='{.data.BOOTSTRAP_API_KEY}' | base64 -d"
}
