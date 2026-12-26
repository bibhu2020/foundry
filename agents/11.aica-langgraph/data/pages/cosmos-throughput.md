url: https://azure.microsoft.com/samples/cosmos-throughput

# Throughput in Azure Cosmos DB

*Made-up sample page for testing AICA. Not official Microsoft information.*

- Throughput is measured in request units per second (RU/s).
- The smallest manual setting for a container is 400 RU/s.
- With autoscale, the container moves between 10 percent and 100 percent of the maximum you set.
- Requests above the limit get error 429 and can be tried again.
- The partition key of a container can't be changed later.
