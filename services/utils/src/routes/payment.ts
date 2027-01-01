import express from "express";
import { payWithStripe, verifyStripe } from "../controllers/payment.js";

const router = express.Router();

router.post("/stripe/create", payWithStripe);
router.post("/stripe/verify", verifyStripe);

export default router;
