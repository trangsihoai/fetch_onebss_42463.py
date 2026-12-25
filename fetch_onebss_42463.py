name: Sync OneBSS 42463 (VNPT Thot Not)

on:
  workflow_dispatch:
    inputs:
      vkyhoadon:
        description: "Kỳ hóa đơn (YYYYMM01, VD: 20261101)"
        required: true
        default: "20261101"
      vkyhoadon_ht:
        description: "Kỳ hóa đơn HT (YYYYMM01, VD: 20261101)"
        required: true
        default: "20261101"
  # Nếu muốn chạy tự động 6h00 sáng hàng ngày (23:00 UTC), bỏ dấu # ở 2 dòng dưới:
  # schedule:
  #   - cron: "0 23 * * *"

jobs:
  sync:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Setup Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Install requests
        run: pip install requests

      - name: Run OneBSS 42463 Sync
        env:
          GAS_WEBAPP_URL: ${{ secrets.GAS_WEBAPP_URL }}
          GAS_API_SECRET: ${{ secrets.GAS_API_SECRET }}
          VKYHOADON: ${{ github.event.inputs.vkyhoadon || '20261101' }}
          VKYHOADON_HT: ${{ github.event.inputs.vkyhoadon_ht || '20261101' }}
        run: python fetch_onebss_42463.py
