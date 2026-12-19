// Optional native fixture. No packages or external network services are needed.
const net = require("node:net");
const server = net.createServer(socket => socket.end());
server.listen(0, "127.0.0.1", () => {
  console.log(server.address().port);
  if (process.argv.includes("--connect")) {
    for (const {host, port} of require("./config.json").endpoints) {
      if (host !== "127.0.0.1" || ![15432, 16379].includes(port)) continue;
      const socket = net.createConnection({host, port});
      socket.on("error", () => console.error("Demo endpoint unavailable", port));
    }
  }
});
setTimeout(() => process.exit(0), 60000);
