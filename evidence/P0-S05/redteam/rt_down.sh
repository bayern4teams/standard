#!/bin/bash
docker ps -aq --filter label=rt=p0s05 | xargs -r docker rm -f -v
