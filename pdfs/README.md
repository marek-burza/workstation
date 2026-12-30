# PDFs

Scripts for joining, optimizing, protecting and verifying PDF files, packaged in a container image together with their dependencies.

```shell
podman pull ghcr.io/marek-burza/pdfs:latest
podman run --rm --userns=keep-id --env-host --network none -v "$PWD:/home/user/workspace" ghcr.io/marek-burza/pdfs:latest pdf_join.py a.pdf b.pdf
podman run --rm --userns=keep-id --env-host --network none -v "$PWD:/home/user/workspace" ghcr.io/marek-burza/pdfs:latest pdf_optimize.py a.pdf
podman run --rm --userns=keep-id --env-host --network none -v "$PWD:/home/user/workspace" ghcr.io/marek-burza/pdfs:latest pdf_protect.py a.pdf PASSWORD
podman run --rm --userns=keep-id --env-host --network none -v "$PWD:/home/user/workspace" ghcr.io/marek-burza/pdfs:latest pdf_integrity.py DIRECTORY PASSWORD
```
