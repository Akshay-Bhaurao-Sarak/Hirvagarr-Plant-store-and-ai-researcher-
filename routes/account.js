const router = require("express").Router();
const crypto = require("node:crypto");
const scrypt = require("node:util").promisify(crypto.scrypt);
const Account = require("../models/account");
const Order = require("../models/order");
const Listing = require("../models/listing");

const { addressFrom, LocationError } = require("../utils/location");
const activeDelivery = member => ({
    account: member._id, fulfillment: { $in: ["delivery", "mixed"] },
    status: { $in: ["placed", "preparing", "out for delivery"] },
});

const cookie = { httpOnly: true, sameSite: "lax", secure: process.env.NODE_ENV === "production", path: "/" };
const lifetime = 7 * 86400000;
const digest = token => crypto.createHash("sha256").update(token).digest("hex");
const field = (value, max = 100) => typeof value === "string" ? value.trim().slice(0, max) : "";

async function identify(req, res, next) {
    const token = req.headers.cookie?.match(/(?:^|;\s*)hirvagaarSession=([a-f0-9]{64})(?:;|$)/)?.[1];
    const session = token && digest(token);
    const expires = { $gt: new Date() };
    req.deviceDigest = session;
    // Continue accepting unexpired cookies issued before multi-device sign-in.
    res.locals.member = session ? await Account.findOne({ $or: [
        { session, expires }, { devices: { $elemMatch: { digest: session, expires } } },
    ] }) : null;
    res.locals.canTrack = Boolean(res.locals.member && req.method === "GET" &&
        await Order.exists(activeDelivery(res.locals.member)));
    res.set("Cache-Control", "private, no-store");
    next();
}

async function passwordHash(password, salt = crypto.randomBytes(16).toString("hex")) {
    const key = await scrypt(password, salt, 64, { N: 32768, maxmem: 67108864 });
    return salt + ":" + key.toString("hex");
}
async function matches(account, password) {
    const result = await passwordHash(password, account?.passwordHash.split(":")[0]);
    return account && crypto.timingSafeEqual(Buffer.from(result), Buffer.from(account.passwordHash));
}
async function signIn(account, res, reset = false) {
    const token = crypto.randomBytes(32).toString("hex");
    const devices = reset ? [] : (account.devices || []).filter(device => device.expires > new Date());
    if (reset) {
        account.session = undefined;
        account.markModified("session");
        account.expires = undefined;
    }
    devices.push({ digest: digest(token), expires: new Date(Date.now() + lifetime) });
    account.devices = devices.slice(-8);
    await account.save();
    res.cookie("hirvagaarSession", token, { ...cookie, maxAge: lifetime });
}

const pages = {
    login: "Log In", signup: "Create Account", track: "Track Delivery",
    orders: "My Orders", addresses: "Saved Addresses",
    wallet: "Hirvagaar Wallet / Payments", profile: "Edit Profile", support: "Help & Support",
    staff: "Store Dashboard",
};
const attempts = new Map();
setInterval(() => attempts.clear(), 60000).unref();
router.use("/:page", (req, res, next) => {
    const { page } = req.params;
    if (!Object.hasOwn(pages, page) && !["logout", "reorder", "location"].includes(page)) return res.sendStatus(404);
    if (!["login", "signup"].includes(page) && !res.locals.member) return res.redirect("/account/login");
    if (page === "track" && !res.locals.canTrack) return res.redirect("/account/orders");
    if (page === "staff" && !res.locals.member.isStaff) return res.sendStatus(403);
    if (req.method === "POST") {
        if (req.headers["sec-fetch-site"] && req.headers["sec-fetch-site"] !== "same-origin") return res.sendStatus(403);
        if (req.headers.origin && URL.parse(req.headers.origin)?.host !== req.get("host")) return res.sendStatus(403);
        if (["login", "signup", "track", "profile"].includes(page)) {
            const n = (attempts.get(req.ip) || 0) + 1;
            attempts.set(req.ip, n);
            if (n > 15) return res.status(429).send("Please try again in a minute.");
        }
    }
    next();
});

async function render(req, res, message = "") {
    const { page } = req.params;
    const { member } = res.locals;
    if (!Object.hasOwn(pages, page)) return res.sendStatus(404);
    const orders = page === "track" ? await Order.find(activeDelivery(member)).sort("-createdAt")
        : page === "orders" ? await Order.find({ account: member._id }).sort("-createdAt")
        : page === "staff" ? await Order.find({ status: { $in: ["placed", "preparing", "out for delivery", "ready for pickup"] } }).sort("createdAt") : [];
    const customers = page === "staff" ? await Account.find({
        "reports.resolved": false,
    }).select("name email phone addresses reports") : [];
    res.render("account", { page, title: pages[page], message, orders, customers });
}
router.get("/:page", (req, res) => render(req, res, req.query.saved === "1" ? "Changes saved." : ""));

router.post("/reorder", async (req, res) => {
    const order = await Order.findOne({ account: res.locals.member._id, reference: field(req.body.reference) });
    if (!order) return res.sendStatus(404);
    const products = await Listing.find({ removed: { $ne: true }, _id: { $in: order.items.map(item => item.listing) } });
    const cart = [];
    for (const item of order.items) {
        const product = products.find(p => p._id.equals(item.listing));
        const price = Number(product?.price);
        if (!product || !Number.isFinite(price)) return res.status(409).json({ error: item.title + " is no longer available." });
        cart.push({ id: product.id, title: product.name, image: product.image, price, quantity: item.quantity });
    }
    res.json(cart);
});

router.post("/:page", async (req, res, next) => {
    const { page } = req.params;
    const b = req.body || {};
    const member = res.locals.member;
    const fail = message => render(req, res.status(400), message);
    const name = field(b.name, 70);
    const email = field(b.email, 254).toLowerCase();
    const password = typeof b.password === "string" ? b.password : "";
    const validPassword = password.length >= 10 && password.length <= 128;
    try {
        switch (page) {
        case "signup":
        case "login": {
            if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || !validPassword) return fail("Enter an email and a password of 10–128 characters.");
            let user;
            if (page === "signup") {
                if (!name) return fail("Enter your name.");
                const home = await addressFrom(b);
                user = new Account({ name, email, addresses: [{ ...home, label: "Home" }], passwordHash: await passwordHash(password) });
            } else {
                user = await Account.findOne({ email }).select("+passwordHash +devices");
                if (!await matches(user, password)) return fail("Check your email and password.");
            }
            await signIn(user, res);
            return res.redirect(303, "/account/orders");
        }
        case "logout":
            await Account.updateOne({ _id: member._id }, {
                $pull: { devices: { digest: req.deviceDigest } }, $inc: { __v: 1 },
            });
            await Account.updateOne({ _id: member._id, session: req.deviceDigest },
                { $unset: { session: 1, expires: 1 } });
            res.clearCookie("hirvagaarSession", cookie);
            return res.redirect(303, "/home");
        case "location": {
            if (b.action === "reset") member.drop = undefined;
            else {
                const place = await addressFrom(b);
                if (b.action === "home") {
                    member.addresses.set(0, { ...place, label: "Home" });
                    member.drop = undefined;
                } else if (b.action === "drop") member.drop = place;
                else return res.sendStatus(400);
            }
            await member.save();
            return res.json({ saved: true });
        }
        case "profile": {
            if (!name) return fail("Enter your name.");
            member.name = name;
            member.phone = field(b.phone, 20);
            member.sms = b.sms === "on";
            member.whatsapp = b.whatsapp === "on";
            if (password) {
                const current = await Account.findById(member._id).select("+passwordHash");
                if (!validPassword || !await matches(current, fieldPassword(b.current))) return fail("Check your current password and use 10–128 characters for the new password.");
                member.passwordHash = await passwordHash(password);
                await signIn(member, res, true);
                return res.redirect(303, "/account/profile?saved=1");
            }
            break;
        }
        case "addresses": {
            const place = member.addresses.find(p => p.id === b.id);
            if (place && b.action === "delete") place.deleteOne();
            else if (place && b.action === "default") {
                const places = member.addresses.filter(p => p !== place);
                member.addresses = [place, ...places];
            } else {
                const data = { ...await addressFrom(b), label: field(b.label, 30), gate: field(b.gate, 140) };
                if (!data.label) return fail("Enter a label and complete address.");
                if (place) place.set(data);
                else if (member.addresses.length < 10) member.addresses.push(data);
                else return fail("You can save up to 10 addresses.");
            }
            break;
        }
        case "wallet": {
            if (b.remove) member.methods.pull(field(b.remove));
            else {
                const value = field(b.last);
                if (!/^\d{4}$/.test(value) || !["Card", "UPI"].includes(b.kind)) return fail("Use only four digits for the payment reminder.");
                member.methods.addToSet(b.kind + " •••• " + value);
            }
            break;
        }
        case "support":
            if (!["Missed delivery", "Damaged plant", "Other"].includes(b.issue) || !field(b.details)) return fail("Select an issue and describe it.");
            member.reports.push({ issue: b.issue, details: field(b.details, 600), created: new Date(), resolved: false });
            break;
        case "staff":
            if (b.report) {
                await Account.updateOne({ "reports._id": field(b.report) }, { $set: { "reports.$.resolved": true } });
            } else {
                if (!["preparing", "out for delivery", "ready for pickup", "completed"].includes(b.status)) return fail("Choose a valid order status.");
                await Order.updateOne({ reference: field(b.reference), status: { $nin: ["pending", "completed"] } }, { status: b.status });
            }
            return res.redirect(303, "/account/staff?saved=1");
        default: return res.sendStatus(404);
        }
        await member.save();
        res.redirect(303, "/account/" + page + "?saved=1");
    } catch (err) {
        if (err instanceof LocationError) {
            if (page === "signup" && err.status === 422) return res.status(422).render("outside", { message: err.message });
            if (page === "location") return res.status(err.status).json({ error: err.message });
            return fail(err.message);
        }
        if (err.code === 11000) return fail("That email is already registered. Please log in.");
        if (err.name === "VersionError") return res.status(409).send("Account changed. Reload and try again.");
        next(err);
    }
});

function fieldPassword(value) {
    return typeof value === "string" ? value.slice(0, 128) : "";
}
module.exports = { identify, router };
