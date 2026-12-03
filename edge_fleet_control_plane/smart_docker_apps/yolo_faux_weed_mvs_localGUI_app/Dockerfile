# Use the camera container's existing JetPack 4 runtime on this Xavier.
ARG BASE_IMAGE=habg21/yolo-faux-weed-mvs-live:jp4
FROM ${BASE_IMAGE}
WORKDIR /workspace
COPY app/ /workspace/app/
COPY run_multicam.py /workspace/run_multicam.py
CMD ["python3", "-u", "/workspace/run_multicam.py"]
