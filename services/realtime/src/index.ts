import express from "express";
import dotenv from "dotenv";
import cors from "cors";
import http from "http";
import { initSocket } from "./socket.js";
import internalRoute from "./routes/internal.js";

dotenv.config();

const app = express();
app.use(cors());
app.use(express.json());
app.get("/healthz", (_req, res) => res.status(200).json({ status: "ok" }));
app.use("/api/v1/internal", internalRoute);

const server = http.createServer(app);
initSocket(server);

server.listen(process.env.PORT || 5004, () => {
  console.log(`Realtime service is running on port ${process.env.PORT || 5004}`);
});
