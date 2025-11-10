FROM docker.elastic.co/elasticsearch/elasticsearch:8.15.0

# Enable single-node development mode and optional plugins
ENV discovery.type=single-node \
    xpack.security.enabled=false \
    ES_JAVA_OPTS="-Xms1g -Xmx1g"

# Uncomment to add common analysis plugins
# RUN elasticsearch-plugin install --batch analysis-icu

