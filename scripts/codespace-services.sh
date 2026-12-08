#!/usr/bin/env bash
set -euo pipefail
sudo service postgresql start
sudo service mariadb start
sudo service redis-server start
