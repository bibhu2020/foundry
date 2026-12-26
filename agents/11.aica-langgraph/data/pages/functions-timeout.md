url: https://azure.microsoft.com/samples/functions-timeout

# Time limits of Azure Functions

*Made-up sample page for testing AICA. Not official Microsoft information.*

- In the Consumption plan, a function stops after 5 minutes. You can raise this to 10 minutes.
- In the Premium plan, the default is 30 minutes, and there is no fixed upper limit.
- A function that answers a web request must reply within 230 seconds in every plan.
- Set the limit with functionTimeout in host.json.
- For longer work, use Durable Functions.
