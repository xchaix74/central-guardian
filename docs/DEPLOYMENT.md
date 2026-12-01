# CG - DEPLOYMENT - v2.0.1 - For Department / University Admin

This guide is for ADMIN, not for student.
Student does NOT install CG. Student only USES CG that admin already installed.
If you are a student, skip to section 7.

## 1. What admin is installing

- 1 server, 1 pool, 1 guardian.
- CG runs in Docker, web on port 8440.
- Pool is 1 flat folder outside repo, e.g. ../cg-cache/pool/
- DB is light index only, db/central.db, rebuildable from pool.
- v2.0.0 = localhost only, 127.0.0.1:8440.
- v2.0.1 = LAN, 0.0.0.0:8440. Use v2.0.1 for department.

## 2. Server spec - minimum for department

- CPU: 4 cores, RAM: 8GB, Disk: 300GB free for pool + 20GB for system.
- OS: Ubuntu 22.04 / 24.04 LTS.
- Docker + Docker Compose installed.
- Static LAN IP for server, e.g. 192.168.100.20. Do NOT use DHCP that changes every reboot.
- Time: server time must be correct, use NTP. CG stores UTC, displays MYT.

## 3. Install - admin only

```bash
git clone https://github.com/xchaix74/central-guardian.git
cd central-guardian
./scripts/dev.sh install
curl http://127.0.0.1:8440/api/health

Must see version 2.0.1, db ok true, pool writable true.
If health fails, DO NOT open firewall yet. Fix CG first.

## 4. Firewall - UFW - MOST IMPORTANT, DO NOT SKIP
CG v2.0.1 opens to LAN. If you open to public internet without firewall, anyone in the world can open your CG page.

Rule: allow LAN only, deny public.

Example: server IP 192.168.100.20, campus LAN 192.168.100.0/24, student lab 192.168.10.0/24.

Bash
sudo ufw status
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from 192.168.100.0/24 to any port 8440 proto tcp comment 'CG LAN only'
sudo ufw allow from 192.168.10.0/24 to any port 8440 proto tcp comment 'CG student lab'
sudo ufw allow 22/tcp comment 'SSH admin only'
sudo ufw enable
sudo ufw status verbose

Test from admin laptop on same LAN:

Bash
curl http://192.168.100.20:8440/api/health
Test from outside LAN / phone hotspot - must FAIL to connect. If it connects from outside, your firewall is wrong. Close it.

DO NOT do:

sudo ufw allow 8440 - this opens to whole world.
Port forward 8440 on university router to public internet.
Put CG behind public domain without token / reverse proxy auth.
If department MUST expose via reverse proxy, put auth in front:

Nginx + basic auth, or university SSO, or VPN only.
Never expose CG bare to internet.
## 5. Pool, backup, and limits - admin must manage
Pool cap: config/cg-config.yaml, max_total_gb 200. Change if department has bigger disk.
Pool path: ../cg-cache/pool/ - must be rw, NOT ro.
Backup: backup db/central.db daily, backup config/cg-config.yaml on change. DO NOT backup whole pool every day - pool is 70GB+. Pool is cache, rebuildable. Backup pool only on schedule, e.g. weekly, or not at all if internet is fast.
Eviction: custodian auto-evicts LRU when over cap. Workflow: SCAN -> VERIFY -> PATCH / DELETE -> EVICT -> REPORT.
Disk full: if disk 90%+, CG will stop fetching. Admin must evict or add disk. Tell students to stop build, do NOT delete pool files by hand.
Logs: errors go to DB cg_errors table, NOT to screen only. Admin checks: curl http://127.0.0.1:8440/api/health - if db ok false, check DB.
## 6. Student use - what student does
Student does NOT install CG server. Student only points his project to CG.

On student laptop, in his project dev.sh / Dockerfile, set CG pool to department server:

For Docker build: use CG as cache source, as in templates/dev.sh and templates/Dockerfile.
For web check: open http://192.168.100.20:8440/ in browser on campus LAN.
If student is at home, NOT on campus LAN / VPN, CG will NOT open. That is CORRECT. Tell student to use campus VPN, or wait until on campus.
Student must NOT:

Install his own CG on same LAN with same port - will clash.
Delete pool files.
Change config/cg-config.yaml on server.
## 7. Troubleshooting - admin checklist
Web cannot open from student laptop: 1) Is student on same LAN / VPN? 2) sudo ufw status - is his subnet allowed? 3) docker ps - is central-guardian Up? 4) curl from server itself http://127.0.0.1:8440/api/health - if ok on server but not from laptop, firewall is the problem, NOT CG.
Build still slow 3000s: 1) Is project dev.sh using CG? Check dev.sh CG_AVAILABLE=1. 2) Is pool warm? First build is slow, second build is fast. 3) Is pool evicted? Check pool files count.
Container Restarting: 1) docker logs central-guardian 2) Check disk full, check pool mount rw, check port 8440 already in use.
DB corrupt: DO NOT delete pool. Delete db/central.db only, then python3 tools/cg-db-rebuild.py - DB rebuilds from pool filenames + SHA.
After Dockerfile change: MUST run ./scripts/dev.sh install, NOT docker compose up -d. Compose up only restarts existing container, does NOT rebuild.
## 8. After install - tell department
Give students 3 lines only:

CG server: http://192.168.100.20:8440/
Only on campus LAN / VPN.
If cannot open, tell admin, do NOT install your own CG.
Questions: No email. Ask in repo Issues at https://github.com/xchaix74/central-guardian
License: GFGF @ 2GF - I got free, I give free.

## 9. Two modes - Personal vs Department - READ THIS, DO NOT CONFUSE

CG has 2 modes. Pick ONE. Do NOT mix.

### Mode A - Personal, 1 user, 1 server - Use localhost

You are the ONLY user. You code DIRECT inside the server, e.g. via SSH / PuTTY / Tailscale to node1.
- Build machine = CG machine = same server.
- CG bind: 127.0.0.1:8440 - localhost only. Use v2.0.0 thinking, even if you run v2.0.1 code.
- You connect: Tailscale / SSH only brings your keyboard to the server. Build runs inside server, talks to CG via localhost.
- Do NOT open port 8440 to LAN. Do NOT add UFW rule for 8440. Do NOT expose CG.
- Example: chai@node1, home in KL, balik kampung, Tailscale to node1, coding via PuTTY inside node1. CG stays localhost. Works, safe, fast.
- You are both developer and admin. Use normal user for coding, sudo only for admin tasks.

### Mode B - Department / University, many users - Use LAN

Many users. Each user has his OWN laptop. CG is on a DIFFERENT server from laptops.
- Build machine = student laptop. CG machine = department server.
- CG bind: 0.0.0.0:8440 - LAN. Use v2.0.1.
- Students connect: LAN / VLAN / University VPN. VPN brings student laptop into campus network, then student talks to CG.
- MUST set UFW: allow LAN / VLAN subnets only, deny public. See section 4.
- Do NOT use Tailscale personal account for 150 students. Use university VLAN / VPN.
- Admin is NOT student. Admin manages CG, students only use CG.

### How to choose

- If build runs INSIDE the same server as CG - Mode A, localhost.
- If build runs on ANOTHER laptop, CG on server - Mode B, LAN.

If you choose wrong mode, CG will look broken, but CG is NOT broken. Mode is wrong.


## Limitation - v2.0.1 - 1 worker, single HTTPServer
- v2.0.1 supports 1 worker only. Web server is python http.server HTTPServer, NOT ThreadingHTTPServer. 1 request at a time, rest queue.
- Brutal test: Level 1 13.9ms, Level 10 331ms avg, Level 100 5.6s avg, 27.4s max. No crash, but latency grows.
- For 150 students concurrent, expect queue. v3 will fix with ThreadingHTTPServer. For now, use v2.0.1 for small class or staggered download, not 150 at same second.
