# Deploying PhotoWorld on Oracle Cloud Always-Free

Target shape: **VM.Standard.E2.1.Micro** (1 OCPU / 1 GB RAM, AMD, always available).

## 1. Provision the VM (OCI console)

- **Compute → Instances → Create instance**
  - Image: Canonical Ubuntu 22.04 (minimal is fine).
  - Shape: `VM.Standard.E2.1.Micro` (Always Free eligible — the one *without* an "AF" badge on Ampere is still fine; E2 is x86).
  - Networking: use the default VCN or create one; give the instance a public IPv4.
  - SSH key: paste your `~/.ssh/id_ed25519.pub`.
  - Boot volume: 50 GB (default; free-tier ceiling is 200 GB total).
- **Networking → Virtual Cloud Networks → \<your VCN\> → Security Lists → Default**: add ingress rules:
  - TCP 80 from `0.0.0.0/0`
  - TCP 443 from `0.0.0.0/0`
  - TCP 22 from your IP only (recommended).
- **DNS**: create an `A` record for your hostname pointing at the instance's public IPv4. Verify with `dig +short photoworld.example.com` before continuing (Let's Encrypt fails if DNS isn't live).

## 2. Open the OS firewall

Oracle's Ubuntu image ships iptables rules that block everything except 22.
```
sudo iptables -I INPUT 6 -p tcp -m multiport --dports 80,443 -j ACCEPT
sudo netfilter-persistent save
```
Verify: `curl -sI http://<public-ip>/` from another machine should hang until we start Caddy, not connection-refuse.

## 3. Add 2 GB swap (1 GB RAM is tight)

```
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

## 4. OCI Object Storage bucket + Instance Principal

- **Object Storage → Buckets → Create Bucket**: name `photoworld`, visibility **Private**, in your home region.
- **Identity → Domains → Default → Dynamic Groups → Create**:
  - Name: `photoworld-vms`
  - Matching rule: `ALL {instance.id = 'ocid1.instance.oc1..xxxxx'}` (paste the VM's OCID from step 1).
- **Identity → Policies → Create** in the bucket's compartment:
  ```
  Allow dynamic-group photoworld-vms to manage object-family in compartment <compartment-name> where target.bucket.name='photoworld'
  ```

## 5. Install app

```
sudo apt update
sudo apt install -y software-properties-common
sudo add-apt-repository -y ppa:deadsnakes/ppa
sudo apt update
sudo apt install -y python3.11 python3.11-venv python3.11-dev git

# Caddy
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | \
  sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | \
  sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update && sudo apt install -y caddy

# App
sudo mkdir -p /opt/photoworld && sudo chown ubuntu:ubuntu /opt/photoworld
git clone <your repo> /opt/photoworld
cd /opt/photoworld
python3.11 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

cp .env.example .env
# Edit .env:
#   OCI_BUCKET=photoworld
#   OCI_REGION=<your home region, e.g. us-phoenix-1>
#   PHOTOWORLD_TOKEN=<paste output of: python -c "import secrets; print(secrets.token_urlsafe(32))">
#   PHOTOWORLD_COOKIE_SECURE=1
```

## 6. systemd + Caddy

```
sudo cp systemd/photoworld.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now photoworld

# Edit the hostname in deploy/Caddyfile first!
sudo cp deploy/Caddyfile /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

Caddy handles Let's Encrypt automatically once DNS points at the VM.

## 7. Verify

```
# App is running and can talk to the bucket:
curl -s http://127.0.0.1:8000/healthz
# → {"ok": true, "bucket": "photoworld", "region": "...", "namespace": "..."}

# Caddy is serving TLS:
curl -sI https://photoworld.example.com/
# → HTTP/2 200

# Watch the logs if anything looks off:
sudo journalctl -u photoworld -f
sudo journalctl -u caddy -f
```

Then hit `https://photoworld.example.com/` in the browser, paste your `PHOTOWORLD_TOKEN` on the login page, and upload a folder.

## Notes for the macOS agent

The agent needs the same `PHOTOWORLD_TOKEN` and the base URL. See `agent/` for its config file — point `base_url` at `https://photoworld.example.com` and `token` at the same value from `.env`.
