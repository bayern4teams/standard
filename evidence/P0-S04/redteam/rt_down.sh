#!/bin/bash
docker ps -aq --filter label=rt=p0s04 | xargs -r docker rm -f -v
