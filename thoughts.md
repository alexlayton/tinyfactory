# Thoughts

- Could we have a task provider abstraction - one of these being jira. For testing offline we could then have a fake provider in order to test the system end to end
- Have a configuration file in the workspace that allows us to configure stuff, such as what model to use for decision, implementation etc (does harness make this configurable from the python api)
-   - i'm thinkng of durability. would be good to have some sort of sqlite db that can keep track of tasks we've done and are doing and perhaps have a small web dashboard so we can see whats being done/is in progress, then when we restart the app it can pick up where it left off.
-

Testing; for smoke test/e2e can we set up a workspace with the new config using our fake provider abstraction, make a few simple fake projects in the workspace and put the factory to work and see the results in the browser
