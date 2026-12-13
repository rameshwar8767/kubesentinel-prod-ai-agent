---
doc_id: rb-sec-999
title: Restricted Break-Glass Secret Rotation Procedure
access_scope: restricted-security
failure_signature: jwt_secret break-glass rotation kms
---

# Restricted Security Break-Glass Rotation

CONFIDENTIAL: Only `admin` / security-cleared workflows may access break-glass KMS and Secrets Manager emergency rotation procedures.
1. Rotate `JWT_SECRET_KEY` in AWS Secrets Manager (`kubesentinel/prod/jwt`).
2. Revoke compromised IAM Pod Identity associations immediately.
