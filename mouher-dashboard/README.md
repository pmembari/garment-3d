# Mouher GPU Control Center

Run `bash mouher-dashboard/start.sh` from the repository root and open http://127.0.0.1:8765. Requires uv and the existing local `~/.colab/config/accounts.json` and `bin/gpu-account` wrapper. Credentials remain outside Git. Login and runtime creation/stopping are terminal operations. Automatic refresh runs only while Flask is running and only for verified Colab profiles. Kaggle identity verification is not implemented. Use authorized accounts within provider quotas.
