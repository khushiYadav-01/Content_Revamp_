import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App.jsx";
import ReviewPage from "./pages/Review.jsx";
import StoryboardDemo from "./pages/StoryboardDemo.jsx";
import "./index.css";

// Simple path-based routing (no react-router needed)
const path = window.location.pathname;
const Root = path.startsWith("/review") ? ReviewPage
           : path.startsWith("/demo")   ? StoryboardDemo   // storyboard preview, no backend needed
           : App;

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <Root />
  </React.StrictMode>
);
