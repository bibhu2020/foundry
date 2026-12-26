url: https://azure.microsoft.com/samples/aks-upgrade

# Upgrade an AKS cluster

*Made-up sample page for testing AICA. Not official Microsoft information.*

- Upgrade one minor version at a time. Skipping a minor version isn't possible.
- The control plane is upgraded first, then each node pool.
- Before you start, look for APIs that the new version no longer has. The portal lists them under Upgrade readiness.
- For production, set the node surge to 33 percent, so that enough nodes stay available.
- An upgrade can't be undone. To go back, create a new cluster with the old version.
- Each minor version is supported for 12 months.
