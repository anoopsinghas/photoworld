# PhotoWorld on OCI — Terraform (IP-only, rsync)

Bootstrap for a real deployment. `terraform apply` creates the VCN, security list, an Always-Free VM (Oracle Linux 9), an Object Storage bucket, and a Dynamic Group + Policy for instance-principal auth. Cloud-init installs Python 3.11, Caddy, and 2 GB swap. App code + `.env` are rsync'd from your Mac after the VM comes up.

Access is over `http://<public-ip>/`. Add a real hostname + Let's Encrypt later by editing `deploy/Caddyfile` and reloading Caddy on the VM.

## Deploy

```
cd deploy/terraform
cp terraform.tfvars.example terraform.tfvars   # fill in
terraform init
terraform apply
```

~2 min for OCI resources; another ~4 min for cloud-init on the VM.

Then, from the repo root:

```
IP=$(cd deploy/terraform && terraform output -raw public_ip)

# 1. Sanity check that cloud-init finished.
ssh opc@$IP 'tail -20 /var/log/photoworld-init.log'

# 2. Push app code.
rsync -avz \
  --exclude .venv --exclude .idea --exclude __pycache__ \
  --exclude _fake_bucket --exclude 'photoworld.db*' --exclude .remember \
  ./ opc@$IP:/opt/photoworld/

# 3. Set up venv + env + services.
TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
ssh opc@$IP "cat > /opt/photoworld/.env <<EOF
OCI_BUCKET=photoworld
OCI_REGION=$(cd deploy/terraform && terraform output -raw region 2>/dev/null || echo us-sanjose-1)
PHOTOWORLD_DB=/opt/photoworld/photoworld.db
PHOTOWORLD_UPLOAD_CONCURRENCY=2
PHOTOWORLD_TOKEN=$TOKEN
PHOTOWORLD_COOKIE_SECURE=0
EOF"
echo "PHOTOWORLD_TOKEN=$TOKEN  ← save this for the browser + macOS agent"

ssh opc@$IP '
  python3.11 -m venv /opt/photoworld/.venv &&
  /opt/photoworld/.venv/bin/pip install --upgrade pip &&
  /opt/photoworld/.venv/bin/pip install -r /opt/photoworld/requirements.txt &&
  sudo install -m 0644 /opt/photoworld/systemd/photoworld.service /etc/systemd/system/photoworld.service &&
  sudo cp /opt/photoworld/deploy/Caddyfile /etc/caddy/Caddyfile &&
  sudo systemctl daemon-reload &&
  sudo systemctl enable --now photoworld caddy
'

# 4. Verify.
ssh opc@$IP 'curl -s http://127.0.0.1:8000/healthz'
curl -sI http://$IP/
```

Open `http://<public-ip>/` in a browser, paste `PHOTOWORLD_TOKEN`.

## Notes

- **Instance principal auth.** The VM authenticates to OCI Object Storage via its dynamic-group membership. No API keys on the VM.
- **VCN CIDR.** Uses `10.1.0.0/16` — the `mnts-license-server` project's VCN uses `10.0.0.0/16`, so they don't collide even in the same tenancy.
- **HTTPS later.** When you're ready for a real hostname, edit `deploy/Caddyfile` to `photoworld.example.com { ... }`, `scp` it up, `sudo systemctl reload caddy`. Caddy auto-issues Let's Encrypt once DNS resolves.
- **`ignore_changes` on the VM.** Once created, subsequent `apply`s won't rebuild the instance — cloud-init only runs on first boot and destroying to re-run it wipes the app's local SQLite DB.

## Teardown

```
terraform destroy
```

Wipes the VM, bucket (**and everything in it**), and IAM resources.
