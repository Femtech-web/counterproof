FROM python:3.12-alpine
WORKDIR /srv/exposure
COPY app.py storage.py validation.py fleet.py domain.py dashboard.html ./
ENV PORT=8080 PYTHONDONTWRITEBYTECODE=1
EXPOSE 8080
CMD ["python", "-u", "app.py"]
