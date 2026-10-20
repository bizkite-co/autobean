FROM public.ecr.aws/lambda/python:3.12

# Pango stack for WeasyPrint. Node runs the Nunjucks invoice renderer.
RUN dnf install -y \
        pango \
        harfbuzz \
        fontconfig \
        freetype \
        glib2 \
        cairo \
        gdk-pixbuf2 \
        dejavu-sans-fonts \
        nodejs \
        npm \
    && dnf clean all

RUN pip install --no-cache-dir "pydantic>=2.0" "weasyprint>=62"

COPY package.json package-lock.json ${LAMBDA_TASK_ROOT}/
RUN npm ci --omit=dev

COPY src ${LAMBDA_TASK_ROOT}/src
COPY templates ${LAMBDA_TASK_ROOT}/templates

ENV INVOICE_FROM_EMAIL=mark@bizkite.net
ENV INVOICE_MAIL_TRANSPORT=office365
ENV INVOICE_GRAPH_TENANT_ID=c88be553-b873-43c6-9680-e8bfc14fe0c8
ENV INVOICE_GRAPH_CLIENT_ID=fe87d8b3-74b9-49ca-aa19-ce4dbce1abc6
ENV INVOICE_TEMPLATE_DIR=templates

CMD ["src.invoice.handler.handler"]
