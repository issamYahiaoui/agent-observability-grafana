import React from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';

import { conversationsUrl } from '../constants';

const Conversations = React.lazy(() => import('../pages/Conversations'));
const Conversation = React.lazy(() => import('../pages/Conversation'));
const Agents = React.lazy(() => import('../pages/Agents'));
const Tools = React.lazy(() => import('../pages/Tools'));

const App = () => (
  <Routes>
    <Route path="conversations" element={<Conversations />} />
    <Route path="conversation" element={<Conversation />} />
    <Route path="agents" element={<Agents />} />
    <Route path="tools" element={<Tools />} />
    <Route path="*" element={<Navigate to={conversationsUrl()} replace />} />
  </Routes>
);

export default App;
