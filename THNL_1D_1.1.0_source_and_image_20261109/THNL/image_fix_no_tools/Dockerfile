ARG THNL_BASE_IMAGE=thnl:1.0
FROM ${THNL_BASE_IMAGE}

LABEL org.opencontainers.image.version="1.5" \
      com.thnl.evaluator-contract-format="1d_design_input" \
      com.thnl.evaluator-contract-version="1" \
      com.thnl.evaluator-contract-sha256="560720d8034b3ea25bd2e4308e89d5e824bde6c8830cddfb3e796675644d4b79"

# Task-parsing conversations run with Pi's tools disabled so the model
# returns the task JSON directly instead of exploring its own session/log.
COPY app/integrations/pi/agent.py /app/integrations/pi/agent.py
COPY app/integrations/pi/session.py /app/integrations/pi/session.py
COPY app/agentic_bo.py /app/agentic_bo.py
COPY app/subsystems/thnl/modules/task.py /app/subsystems/thnl/modules/task.py
COPY app/subsystems/thnl/modules/acquisition.py /app/subsystems/thnl/modules/acquisition.py
COPY app/subsystems/thnl/modules/initialization.py /app/subsystems/thnl/modules/initialization.py
COPY app/subsystems/thnl/grid.py /app/subsystems/thnl/grid.py
COPY app/subsystems/thnl/fixed_input.py /app/subsystems/thnl/fixed_input.py
COPY app/subsystems/thnl/evaluator_contract.py /app/subsystems/thnl/evaluator_contract.py
COPY app/subsystems/thnl/evaluator_default_input.json /app/subsystems/thnl/evaluator_default_input.json
COPY app/modules/surrogate.py /app/modules/surrogate.py
COPY app/prompts.py /app/prompts.py
