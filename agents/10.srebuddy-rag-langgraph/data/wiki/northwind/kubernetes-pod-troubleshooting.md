---
title: "Northwind Kubernetes pod troubleshooting"
application: Northwind
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-10-31
sample: true
---

# Northwind Kubernetes pod troubleshooting

Set the namespace first: `export NS=<namespace>`.

```bash
kubectl get pods -n $NS
kubectl describe pod <pod> -n $NS
kubectl logs deployment/apigateway-nestjs -n $NS --tail=200
kubectl logs <pod> -n $NS --previous
```

| Status | Likely cause | Action |
|---|---|---|
| `CrashLoopBackOff` | Missing setting or no database | Read the `--previous` log |
| `ImagePullBackOff` | Wrong tag or no registry access | Check the image name and pull secret |
| `OOMKilled` | Memory limit reached | Raise the limit, look for a leak |
| `Pending` | No room on the nodes | Check node capacity |
| `Running` but no traffic | Readiness check failing | Check the port and path |

## `Invalid URL` at startup

The Northwind API reads `DATABASE_URL` as soon as it starts. If it is empty, the pod crashes with `Invalid URL`. Check the Kubernetes secret.

## Test without the ingress

```bash
kubectl port-forward service/apigateway-nestjs-service 3001:80 -n $NS
```

If this works, the fault is in the ingress or DNS.
