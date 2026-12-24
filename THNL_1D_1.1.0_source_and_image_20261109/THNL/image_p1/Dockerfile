ARG THNL_BASE_IMAGE=thnl:1.5-p0
FROM ${THNL_BASE_IMAGE}

LABEL org.opencontainers.image.version="1.5-p1" \
      com.thnl.harness.externalized="prompts+context_policy" \
      com.thnl.harness.default-dir="/app/harness" \
      com.thnl.k4-fix="checkpoint-always" \
      com.thnl.evaluator-contract-format="1d_design_input" \
      com.thnl.evaluator-contract-version="1" \
      com.thnl.evaluator-contract-sha256="560720d8034b3ea25bd2e4308e89d5e824bde6c8830cddfb3e796675644d4b79"

# 构建上下文必须是 THNL/ 目录：
#   docker build -f image_p1/Dockerfile -t thnl:1.5-p1 .
# 提示词与 tool_policy.json 直接取自 THNL/harness（治理模板单一来源），
# 避免镜像内置默认值与治理模板出现两份可能漂移的副本。

# p1：提示词与上下文截断常数外置；默认目录 /app/harness，可被只读挂载覆盖。
ENV THNL_HARNESS_DIR=/app/harness

COPY image_p1/app/harness_prompts.py /app/harness_prompts.py
COPY image_p1/app/prompts.py /app/prompts.py
COPY image_p1/app/subsystems/thnl/prompts.py /app/subsystems/thnl/prompts.py
COPY image_p1/app/subsystems/thnl/modules/acquisition.py /app/subsystems/thnl/modules/acquisition.py
COPY image_p1/app/subsystems/thnl/modules/stop.py /app/subsystems/thnl/modules/stop.py
COPY harness/prompts/ /app/harness/prompts/
COPY harness/tool_policy.json /app/harness/tool_policy.json
